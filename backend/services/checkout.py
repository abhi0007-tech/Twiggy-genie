"""Previews and atomic confirmed orders. Callers own the single transaction commit."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.auth import resolve_current_user
from backend.config import Settings
from backend.models import (
    Address, Cart, CartItem, Conversation, Dish, Order, OrderConfirmation, OrderItem,
    OrderStatusHistory, Restaurant, UserProfile,
)
from backend.schemas.checkout import OrderPlaced, OrderPreview, PlaceOrderRequest, PreviewOrderRequest
from backend.schemas.profile import AddressRead
from backend.services.cart import HIGH_VALUE_TOTAL, CartError, CartService, command


class PreviewError(CartError):
    pass


def reject_confirmation(code: str):
    messages = {
        "CONFIRMATION_NOT_FOUND": "Confirmation not found.",
        "CONFIRMATION_EXPIRED": "Confirmation has expired; request a new preview.",
        "CONFIRMATION_USED": "Confirmation has already been used.",
        "CONFIRMATION_STALE": "The cart changed; request a new preview.",
        "CONFIRMATION_SUPERSEDED": "A newer preview replaced this confirmation.",
        "CART_CHANGED": "The cart or confirmed details changed; request a new preview.",
        "WARNINGS_NOT_ACKNOWLEDGED": "Acknowledge every warning from the confirmation before ordering.",
    }
    raise PreviewError(code, messages[code], 404 if code.endswith("NOT_FOUND") else 409)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _warnings(view, profile):
    warnings = []
    if profile.default_budget is not None and view.total > profile.default_budget:
        warnings.append("OVER_DEFAULT_BUDGET")
    if view.total > HIGH_VALUE_TOTAL:
        warnings.append("HIGH_VALUE")
    if any(item.safety.status == "unverified" for item in view.items):
        warnings.append("ALLERGEN_UNVERIFIED")
    return sorted(warnings)


def _limits(view, profile):
    limits = view.model_dump(mode="json", include={
        "budget_limit", "budget_source", "budget_strict", "eta_limit_minutes", "eta_source",
    })
    limits["profile_default_budget"] = str(profile.default_budget) if profile.default_budget is not None else None
    return limits


def preview_order(session: Session, token: str, settings: Settings,
                  request: PreviewOrderRequest | dict | None = None, *,
                  conversation_id: UUID | None = None) -> OrderPreview:
    request = command(PreviewOrderRequest, {} if request is None else request)
    service = CartService(session, token, settings, address_id=request.address_id,
                          conversation_id=conversation_id)
    with session.begin_nested():
        # The shared recheck locks the owned user/cart until the caller's commit,
        # including while all snapshots and this confirmation are written.
        view = service.recheck(require_items=True)
        cart = session.get(Cart, view.id)
        profile = session.get(UserProfile, cart.user_id)
        address = session.get(Address, view.address_id)
        latest_created = session.scalar(select(func.max(OrderConfirmation.created_at)).where(
            OrderConfirmation.cart_id == cart.id, OrderConfirmation.user_id == cart.user_id,
        ))
        created = utc_now()
        # Strict ordering even for a coarse/frozen clock: latest-preview validity
        # must be deterministic. Locks serialize previews and cart edits.
        if latest_created is not None:
            created = max(created, latest_created + timedelta(microseconds=1))
        confirmation = OrderConfirmation(
            id=uuid4(), user_id=cart.user_id, cart_id=cart.id, cart_version=cart.version,
            address_id=address.id, items_snapshot=[item.model_dump(mode="json") for item in view.items],
            prices_snapshot={item.dish_id: str(item.unit_price) for item in view.items},
            address_snapshot=AddressRead.model_validate(address).model_dump(mode="json"),
            limits_snapshot=_limits(view, profile), total_amount=view.total, warning_codes=_warnings(view, profile),
            created_at=created, expires_at=created + timedelta(minutes=5),
        )
        session.add(confirmation)
        session.flush()
        return OrderPreview(confirmation_id=confirmation.id, expires_at=confirmation.expires_at,
                            items=view.items, total=view.total, delivery_minutes=view.delivery_minutes,
                            warning_codes=confirmation.warning_codes)


def confirmation_details(session: Session, token: str, settings: Settings, confirmation_id: UUID | str) -> dict:
    """What a confirmation is for, read from its own snapshots: restaurant name,
    delivery address (no coordinates) and the limits that applied. Read-only; the
    confirmation must belong to the token's user."""
    user = resolve_current_user(token, session, settings)
    confirmation = session.scalar(select(OrderConfirmation).where(
        OrderConfirmation.id == UUID(str(confirmation_id)), OrderConfirmation.user_id == user.id))
    if confirmation is None:
        reject_confirmation("CONFIRMATION_NOT_FOUND")
    restaurant_ids = {item["restaurant_id"] for item in confirmation.items_snapshot}
    name = session.scalar(select(Restaurant.name).where(Restaurant.id == next(iter(restaurant_ids)))) \
        if len(restaurant_ids) == 1 else None
    address, limits = confirmation.address_snapshot, confirmation.limits_snapshot
    return {
        "restaurant_name": name,
        "address": {key: address.get(key) for key in ("label", "address_line", "city")},
        "limits": {key: limits.get(key) for key in ("budget_limit", "budget_source", "eta_limit_minutes",
                                                     "eta_source")},
    }


def validate_confirmation(session: Session, token: str, settings: Settings,
                          confirmation_id: UUID | str) -> OrderConfirmation:
    """Check ownership, expiry, one-use state, cart version and latest-preview ID.

    Old rows/snapshots remain intact. Validation never consumes a confirmation.
    Keep this transaction open through the order operation to retain locks.
    """
    try:
        confirmation_id = TypeAdapter(UUID).validate_python(confirmation_id)
    except ValidationError:
        raise PreviewError("INVALID_ARGUMENTS", "Check the confirmation ID.", 422) from None
    with session.begin_nested():
        user, cart = CartService(session, token, settings)._cart(lock=True)
        confirmation = session.scalar(select(OrderConfirmation).where(
            OrderConfirmation.id == confirmation_id, OrderConfirmation.user_id == user.id,
        ).with_for_update().execution_options(populate_existing=True))
        if confirmation is None:
            reject_confirmation("CONFIRMATION_NOT_FOUND")
        if confirmation.used_at is not None:
            reject_confirmation("CONFIRMATION_USED")
        if utc_now() >= confirmation.expires_at:
            reject_confirmation("CONFIRMATION_EXPIRED")
        if cart is None or confirmation.cart_id != cart.id or confirmation.cart_version != cart.version:
            reject_confirmation("CONFIRMATION_STALE")
        latest_id = session.scalar(select(OrderConfirmation.id).where(
            OrderConfirmation.cart_id == cart.id, OrderConfirmation.user_id == user.id,
        ).order_by(OrderConfirmation.created_at.desc(), OrderConfirmation.id.desc()).limit(1))
        if latest_id != confirmation.id:
            reject_confirmation("CONFIRMATION_SUPERSEDED")
        return confirmation


def _lock_checkout_inputs(session, cart, confirmation, conversation_id):
    # Keep values stable between the final recheck and commit. Other checkout/cart
    # operations take user -> cart -> confirmation locks in that order first.
    for statement in (
        select(UserProfile.user_id).where(UserProfile.user_id == confirmation.user_id),
        select(Address.id).where(Address.id == confirmation.address_id, Address.user_id == confirmation.user_id),
        select(Restaurant.id).where(Restaurant.id == cart.restaurant_id),
    ):
        session.execute(statement.with_for_update(read=True)).all()
    ids = session.scalars(select(CartItem.dish_id).where(CartItem.cart_id == cart.id)
                         .order_by(CartItem.dish_id).with_for_update(read=True)).all()
    session.execute(select(Dish.id).where(Dish.id.in_(ids)).order_by(Dish.id).with_for_update(read=True)).all()
    if conversation_id is not None:
        session.execute(select(Conversation.id).where(
            Conversation.id == conversation_id, Conversation.user_id == confirmation.user_id,
        ).with_for_update(read=True)).all()


def place_order(session: Session, token: str, settings: Settings, request: PlaceOrderRequest | dict, *,
                conversation_id: UUID | None = None) -> OrderPlaced:
    request = command(PlaceOrderRequest, request)
    with session.begin_nested():
        try:
            confirmation = validate_confirmation(session, token, settings, request.confirmation_id)
        except PreviewError as error:
            if error.code in {"CONFIRMATION_STALE", "CONFIRMATION_SUPERSEDED"}:
                reject_confirmation("CART_CHANGED")
            raise
        if session.scalar(select(Order.id).where(Order.confirmation_id == confirmation.id)) is not None:
            reject_confirmation("CONFIRMATION_USED")
        if not set(confirmation.warning_codes).issubset(request.acknowledged_warnings):
            reject_confirmation("WARNINGS_NOT_ACKNOWLEDGED")
        cart = session.get(Cart, confirmation.cart_id)
        _lock_checkout_inputs(session, cart, confirmation, conversation_id)
        service = CartService(session, token, settings, address_id=confirmation.address_id,
                              conversation_id=conversation_id)
        try:
            view = service.recheck(require_items=True)
        except CartError as error:
            if error.code == "EMPTY_CART":
                reject_confirmation("CART_CHANGED")
            raise
        profile = session.get(UserProfile, confirmation.user_id, populate_existing=True)
        address = session.get(Address, confirmation.address_id, populate_existing=True)
        items = [item.model_dump(mode="json") for item in view.items]
        if (items != confirmation.items_snapshot
                or {item.dish_id: str(item.unit_price) for item in view.items} != confirmation.prices_snapshot
                or view.total != confirmation.total_amount
                or AddressRead.model_validate(address).model_dump(mode="json") != confirmation.address_snapshot
                or _limits(view, profile) != confirmation.limits_snapshot
                or _warnings(view, profile) != confirmation.warning_codes):
            reject_confirmation("CART_CHANGED")
        placed_at = max(utc_now(), confirmation.created_at)
        if placed_at >= confirmation.expires_at:
            reject_confirmation("CONFIRMATION_EXPIRED")
        confirmation.used_at = placed_at
        session.flush()
        restaurant = service._restaurant(view.restaurant_id, address, strict=True)
        order = Order(id=uuid4(), user_id=confirmation.user_id, confirmation_id=confirmation.id,
                      restaurant_id=view.restaurant_id, restaurant_name=restaurant.name,
                      address_snapshot=deepcopy(confirmation.address_snapshot), total_amount=view.total,
                      status="PLACED", created_at=placed_at, updated_at=placed_at)
        session.add(order)
        session.flush()
        session.add_all([OrderItem(order_id=order.id, dish_id=item.dish_id, dish_id_snapshot=item.dish_id,
                                  dish_name=item.name, quantity=item.quantity, unit_price=item.unit_price)
                         for item in view.items])
        session.flush()
        session.add(OrderStatusHistory(order_id=order.id, status="PLACED", created_at=placed_at))
        session.flush()
        service._reset_cart(cart)
        return OrderPlaced(order_id=order.id, status="PLACED", total=view.total, delivery_minutes=view.delivery_minutes)
