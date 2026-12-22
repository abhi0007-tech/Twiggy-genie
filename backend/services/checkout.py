"""Order previews and confirmation validity. Callers own the transaction commit.

No orders are placed here. A future checkout caller must also recheck current
catalogue/profile/address values before consuming a validated confirmation.
"""
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.config import Settings
from backend.models import Address, Cart, OrderConfirmation, UserProfile
from backend.schemas.checkout import OrderPreview, PreviewOrderRequest
from backend.schemas.profile import AddressRead
from backend.services.cart import CartError, CartService, command


class PreviewError(CartError):
    pass


def reject_confirmation(code: str):
    messages = {
        "CONFIRMATION_NOT_FOUND": "Confirmation not found.",
        "CONFIRMATION_EXPIRED": "Confirmation has expired; request a new preview.",
        "CONFIRMATION_USED": "Confirmation has already been used.",
        "CONFIRMATION_STALE": "The cart changed; request a new preview.",
        "CONFIRMATION_SUPERSEDED": "A newer preview replaced this confirmation.",
    }
    raise PreviewError(code, messages[code], 404 if code.endswith("NOT_FOUND") else 409)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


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
        warnings = []
        if profile.default_budget is not None and view.total > profile.default_budget:
            warnings.append("OVER_DEFAULT_BUDGET")
        if view.total > 2000:
            warnings.append("HIGH_VALUE")
        if any(item.safety.status == "unverified" for item in view.items):
            warnings.append("ALLERGEN_UNVERIFIED")
        latest_created = session.scalar(select(func.max(OrderConfirmation.created_at)).where(
            OrderConfirmation.cart_id == cart.id, OrderConfirmation.user_id == cart.user_id,
        ))
        created = utc_now()
        # Strict ordering even for a coarse/frozen clock: latest-preview validity
        # must be deterministic. Locks serialize previews and cart edits.
        if latest_created is not None:
            created = max(created, latest_created + timedelta(microseconds=1))
        limits = view.model_dump(mode="json", include={
            "budget_limit", "budget_source", "budget_strict", "eta_limit_minutes", "eta_source",
        })
        limits["profile_default_budget"] = (str(profile.default_budget)
                                            if profile.default_budget is not None else None)
        confirmation = OrderConfirmation(
            id=uuid4(), user_id=cart.user_id, cart_id=cart.id, cart_version=cart.version,
            address_id=address.id, items_snapshot=[item.model_dump(mode="json") for item in view.items],
            prices_snapshot={item.dish_id: str(item.unit_price) for item in view.items},
            address_snapshot=AddressRead.model_validate(address).model_dump(mode="json"),
            limits_snapshot=limits, total_amount=view.total, warning_codes=sorted(warnings),
            created_at=created, expires_at=created + timedelta(minutes=5),
        )
        session.add(confirmation)
        session.flush()
        return OrderPreview(confirmation_id=confirmation.id, expires_at=confirmation.expires_at,
                            items=view.items, total=view.total, delivery_minutes=view.delivery_minutes,
                            warning_codes=confirmation.warning_codes)


def validate_confirmation(session: Session, token: str, settings: Settings,
                          confirmation_id: UUID | str) -> OrderConfirmation:
    """Check ownership, expiry, one-use state, cart version and latest-preview ID.

    Old rows/snapshots remain intact. Validation never consumes a confirmation.
    Keep this transaction open through the future order operation to retain locks.
    """
    try:
        confirmation_id = TypeAdapter(UUID).validate_python(confirmation_id)
    except ValidationError:
        raise PreviewError("INVALID_ARGUMENTS", "Check the confirmation ID.", 422) from None
    with session.begin_nested():
        user, cart = CartService(session, token, settings)._cart(lock=True)
        confirmation = session.scalar(select(OrderConfirmation).where(
            OrderConfirmation.id == confirmation_id, OrderConfirmation.user_id == user.id,
        ).execution_options(populate_existing=True))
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
