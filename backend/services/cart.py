"""Token-scoped cart operations. Callers commit; operations only flush savepoints.

Provide the active owned conversation_id from trusted caller context when in a
chat. No user ID, allergy override or limit-source override is accepted. All
mutations lock the authenticated user, then their cart, to serialize creation
and edits. A failed operation rolls back its own savepoint, including version.
"""
from decimal import Decimal
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, load_only

from backend.auth import resolve_current_user
from backend.config import Settings
from backend.guardrails import assess_dish
from backend.models import Cart, CartItem, Conversation, Dish, Restaurant, User, UserProfile
from backend.schemas.cart import (
    AddCartItem, CartItemRead, CartRead, RelaxCartLimits, RemoveCartItem, ReplaceCartItem,
    UpdateCartConstraints, UpdateCartItem,
)
from backend.services.catalogue import CatalogueError, RESTAURANT_FIELDS, restaurant_is_open, user_context
from backend.services.delivery import delivery_minutes


# The most of one dish a cart line may hold, for MCP and REST alike. Not a schema bound:
# the tool schemas keep their storage limit and error codes; a larger quantity is
# refused here with the existing INVALID_QUANTITY code.
MAX_LINE_QUANTITY = 50
# A total above this draws a warning: HIGH_TOTAL on the cart, HIGH_VALUE on the preview.
HIGH_VALUE_TOTAL = Decimal("2000")


class CartError(CatalogueError):
    """Fixed-code business rejection; messages never contain submitted values."""


def reject(code: str) -> None:
    messages = {
        "INVALID_QUANTITY": f"Quantity must be a whole number from 1 to {MAX_LINE_QUANTITY} for each dish.",
        "INVALID_ARGUMENTS": "Check the cart input fields.",
        "EMPTY_CART": "Add an item before previewing an order.",
        "CONVERSATION_NOT_FOUND": "Conversation not found.",
        "DISH_NOT_FOUND": "Dish not found.",
        "CART_ITEM_NOT_FOUND": "Item not found in your cart.",
        "RESTAURANT_NOT_FOUND": "Restaurant not found.",
        "RESTAURANT_MISMATCH": "Remove all items before switching restaurants, or clear through the Twiggy app.",
        "RESTAURANT_CLOSED": "Restaurant is closed.",
        "CITY_MISMATCH": "Restaurant is outside the selected address city.",
        "DIET_VIOLATION": "A cart dish conflicts with your diet.",
        "ALLERGEN_VIOLATION": "A cart dish conflicts with your allergies.",
        "LIMIT_LOOSENING_NOT_ALLOWED": "Cart limits can only be tightened by this operation.",
        "INVALID_LIMIT_CHANGE": "Only raising or removing a limit is allowed here; tighten with update_cart_constraints.",
        "BUDGET_EXCEEDED": "The cart exceeds the hard budget limit.",
        "ETA_EXCEEDED": "The cart exceeds the delivery-time limit.",
    }
    status = 422 if code.startswith("INVALID_") else (404 if code.endswith("NOT_FOUND") else 409)
    raise CartError(code, messages[code], status)


def command(model, data):
    try:
        return model.model_validate(data)
    except ValidationError as error:
        reject("INVALID_QUANTITY" if any(e["loc"] == ("quantity",) for e in error.errors())
               else "INVALID_ARGUMENTS")


class CartService:
    def __init__(self, session: Session, token: str, settings: Settings, *,
                 address_id: UUID | None = None, conversation_id: UUID | None = None):
        self.session = session
        self._token = token
        self.settings = settings
        self.address_id = address_id
        self.conversation_id = conversation_id

    def _cart(self, *, lock: bool):
        user = resolve_current_user(self._token, self.session, self.settings)
        if lock:
            self.session.execute(select(User.id).where(User.id == user.id).with_for_update()).one()
        statement = select(Cart).where(Cart.user_id == user.id).execution_options(populate_existing=True)
        if lock:
            statement = statement.with_for_update()
        return user, self.session.scalar(statement)

    def _context(self, user):
        # Refresh a previously loaded profile before applying current restrictions.
        self.session.get(UserProfile, user.id, populate_existing=True)
        try:
            profile, address = user_context(self.session, user.id, self.address_id)
        except CatalogueError as error:
            raise CartError(error.code, str(error), error.status_code) from None
        self.session.refresh(address)
        allergies = list(profile.allergens)
        if self.conversation_id is not None:
            conversation = self.session.scalar(select(Conversation).where(
                Conversation.id == self.conversation_id, Conversation.user_id == user.id,
            ).execution_options(populate_existing=True))
            if conversation is None:
                reject("CONVERSATION_NOT_FOUND")
            allergies.extend(conversation.chat_allergies)
        return profile, address, allergies

    def _items(self, cart):
        if cart is None:
            return {}
        return {row.dish_id: row for row in self.session.scalars(select(CartItem).where(
            CartItem.cart_id == cart.id,
        ).execution_options(populate_existing=True))}

    def _restaurant(self, restaurant_id, address, *, strict):
        restaurant = self.session.scalar(select(Restaurant).where(
            Restaurant.id == restaurant_id,
        ).options(load_only(*RESTAURANT_FIELDS, raiseload=True)).execution_options(populate_existing=True))
        if restaurant is None:
            reject("RESTAURANT_NOT_FOUND")
        if strict and restaurant.city != address.city:
            reject("CITY_MISMATCH")
        if strict and not restaurant_is_open(restaurant.is_open, restaurant.open_hours,
                                             self.settings.check_opening_hours):
            reject("RESTAURANT_CLOSED")
        return restaurant

    def _describe(self, cart, quantities, context, *, strict: bool):
        profile, address, allergies = context
        view = CartRead(
            **({name: getattr(cart, name) for name in (
                "id", "restaurant_id", "version", "budget_limit", "budget_source", "budget_strict",
                "eta_limit_minutes", "eta_source",
            )} if cart is not None else {}), address_id=address.id, city=address.city,
        )
        restaurant = None
        if view.restaurant_id is not None:
            restaurant = self._restaurant(view.restaurant_id, address, strict=strict)
        dishes = {row.id: row for row in self.session.scalars(select(Dish).where(
            Dish.id.in_(quantities),
        ).execution_options(populate_existing=True))} if quantities else {}
        for dish_id, quantity in sorted(quantities.items()):
            dish = dishes.get(dish_id)
            if dish is None:
                reject("DISH_NOT_FOUND")
            if restaurant is None or dish.restaurant_id != restaurant.id:
                reject("RESTAURANT_MISMATCH")
            if not 1 <= quantity <= 2147483647:
                reject("INVALID_QUANTITY")
            safety = assess_dish(diet=profile.diet, name=dish.name, veg_type=dish.veg_type,
                                 jain_friendly=dish.jain_friendly, dish_allergens=dish.allergens,
                                 user_allergens=allergies)
            if strict and safety.status == "blocked":
                reject(safety.reason_code)
            if safety.status == "unverified":
                view.warning_codes.append("UNKNOWN_ALLERGEN")
            view.items.append(CartItemRead(dish_id=dish.id, restaurant_id=dish.restaurant_id,
                                          name=dish.name, quantity=quantity, unit_price=dish.price,
                                          line_total=dish.price * quantity, prep_minutes=dish.prep_minutes,
                                          safety=safety))
        view.total = sum((item.line_total for item in view.items), Decimal("0.00"))
        if view.items:
            view.delivery_minutes = delivery_minutes(max(item.prep_minutes for item in view.items),
                float(restaurant.lat), float(restaurant.lng), float(address.lat), float(address.lng))
        if view.budget_limit is not None and view.total > view.budget_limit:
            if strict and view.budget_strict:
                reject("BUDGET_EXCEEDED")
            if not view.budget_strict:
                view.warning_codes.append("PROFILE_BUDGET_EXCEEDED")
        if strict and view.eta_limit_minutes is not None and view.delivery_minutes > view.eta_limit_minutes:
            reject("ETA_EXCEEDED")
        if view.total > HIGH_VALUE_TOTAL:
            view.warning_codes.append("HIGH_TOTAL")
        view.warning_codes = sorted(set(view.warning_codes))
        return view

    def view_cart(self) -> CartRead:
        user, cart = self._cart(lock=False)
        return self._describe(cart, {key: row.quantity for key, row in self._items(cart).items()},
                              self._context(user), strict=False)

    def recheck(self, *, require_items: bool = False) -> CartRead:
        with self.session.begin_nested():
            user, cart = self._cart(lock=True)
            quantities = {key: row.quantity for key, row in self._items(cart).items()}
            if require_items and not quantities:
                reject("EMPTY_CART")
            return self._describe(cart, quantities, self._context(user), strict=True)

    def add_item(self, data: AddCartItem | dict) -> CartRead:
        return self._change("add", command(AddCartItem, data))

    def update_item(self, data: UpdateCartItem | dict) -> CartRead:
        return self._change("update", command(UpdateCartItem, data))

    def replace_item(self, data: ReplaceCartItem | dict) -> CartRead:
        return self._change("replace", command(ReplaceCartItem, data))

    def remove_item(self, data: RemoveCartItem | dict) -> CartRead:
        return self._change("remove", command(RemoveCartItem, data))

    def update_constraints(self, data: UpdateCartConstraints | dict) -> CartRead:
        return self._change("constraints", command(UpdateCartConstraints, data))

    def _change(self, action, data):
        with self.session.begin_nested():
            user, cart = self._cart(lock=True)
            context = self._context(user)
            rows = self._items(cart)
            quantities = {key: row.quantity for key, row in rows.items()}
            if action in {"update", "remove", "replace"} and data.dish_id not in rows:
                reject("CART_ITEM_NOT_FOUND")
            candidate = CartRead(**({name: getattr(cart, name) for name in (
                "id", "restaurant_id", "version", "budget_limit", "budget_source", "budget_strict",
                "eta_limit_minutes", "eta_source",
            )} if cart else {}))
            if action == "remove":
                del quantities[data.dish_id]
            else:
                if candidate.budget_limit is None and not rows and data.budget_limit is None:
                    candidate.budget_limit = context[0].default_budget
                    candidate.budget_source = "profile" if candidate.budget_limit is not None else None
                for field in ("budget_limit", "eta_limit_minutes"):
                    requested = getattr(data, field)
                    previous = getattr(candidate, field)
                    if requested is not None:
                        if previous is not None and requested > previous:
                            reject("LIMIT_LOOSENING_NOT_ALLOWED")
                        setattr(candidate, field, requested)
                        if field == "budget_limit":
                            candidate.budget_source, candidate.budget_strict = "request", True
                        else:
                            candidate.eta_source = "request"
                target = None
                if action in {"add", "update", "replace"}:
                    target = data.replacement_dish_id if action == "replace" else data.dish_id
                if action in {"add", "replace"}:
                    dish = self.session.get(Dish, target, populate_existing=True)
                    if dish is None:
                        reject("DISH_NOT_FOUND")
                    self._restaurant(dish.restaurant_id, context[1], strict=True)
                    if rows and candidate.restaurant_id != dish.restaurant_id:
                        reject("RESTAURANT_MISMATCH")
                    candidate.restaurant_id = dish.restaurant_id
                if action == "add":
                    quantities[target] = quantities.get(target, 0) + data.quantity
                elif action == "update":
                    quantities[data.dish_id] = data.quantity
                elif action == "replace":
                    quantity = data.quantity if data.quantity is not None else quantities[data.dish_id]
                    del quantities[data.dish_id]
                    quantities[target] = quantities.get(target, 0) + quantity
            if action in {"add", "update", "replace"} and any(q > MAX_LINE_QUANTITY for q in quantities.values()):
                reject("INVALID_QUANTITY")
            # Evaluate the entire proposed cart before changing a single stored item.
            result = self._describe(candidate, quantities, context, strict=action != "remove")
            policy = ("restaurant_id", "budget_limit", "budget_source", "budget_strict",
                      "eta_limit_minutes", "eta_source")
            changed = cart is None or quantities != {key: row.quantity for key, row in rows.items()} or any(
                getattr(candidate, field) != getattr(cart, field) for field in policy)
            if not changed:
                return result
            if cart is None:
                cart = Cart(user_id=user.id, version=0)
                self.session.add(cart)
            for field in policy:
                setattr(cart, field, getattr(candidate, field))
            cart.version += 1
            self.session.flush()
            for key, row in rows.items():
                if key not in quantities:
                    self.session.delete(row)
                else:
                    row.quantity = quantities[key]
            for key, quantity in quantities.items():
                if key not in rows:
                    self.session.add(CartItem(cart_id=cart.id, dish_id=key,
                                              restaurant_id=cart.restaurant_id, quantity=quantity))
            self.session.flush()
            return result.model_copy(update={"id": cart.id, "version": cart.version})

    def relax_limits(self, data: RelaxCartLimits | dict) -> CartRead:
        """Application-only: raise or remove a request limit after a trusted user approval.

        Never dispatch this from MCP, a model tool or a tool-supplied approval flag.
        The caller verifies the approval. Tightening is refused here (use
        update_constraints, which rechecks the cart). A change bumps the cart version,
        so any earlier preview becomes stale.
        """
        data = command(RelaxCartLimits, data)
        with self.session.begin_nested():
            user, cart = self._cart(lock=True)
            context = self._context(user)
            if cart is None:
                cart = Cart(user_id=user.id, version=0)
                self.session.add(cart)
                self.session.flush()
            changed = False
            for field, source_field in (("budget_limit", "budget_source"), ("eta_limit_minutes", "eta_source")):
                if field not in data.model_fields_set:
                    continue
                requested, previous = getattr(data, field), getattr(cart, field)
                if requested is not None and previous is not None and requested < previous:
                    reject("INVALID_LIMIT_CHANGE")
                if requested != previous or (field == "budget_limit" and requested is not None
                                             and not cart.budget_strict):
                    changed = True
                setattr(cart, field, requested)
                setattr(cart, source_field, "request" if requested is not None else None)
                if field == "budget_limit":
                    cart.budget_strict = requested is not None
            if changed:
                cart.version += 1
            self.session.flush()
            return self._describe(cart, {key: row.quantity for key, row in self._items(cart).items()},
                                  context, strict=False)

    def reset_request_limits(self) -> CartRead:
        """Application-only, when the user starts a new chat: drop request limits, keep items.

        A non-empty cart falls back to the soft profile budget, as on a first add.
        """
        with self.session.begin_nested():
            user, cart = self._cart(lock=True)
            context = self._context(user)
            if cart is None:
                return CartRead()
            rows = self._items(cart)
            profile_budget = context[0].default_budget if rows else None
            target = {"budget_limit": profile_budget,
                      "budget_source": "profile" if profile_budget is not None else None,
                      "budget_strict": False, "eta_limit_minutes": None, "eta_source": None}
            if any(getattr(cart, field) != value for field, value in target.items()):
                for field, value in target.items():
                    setattr(cart, field, value)
                cart.version += 1
                self.session.flush()
            return self._describe(cart, {key: row.quantity for key, row in rows.items()}, context, strict=False)

    def clear_cart(self) -> CartRead:
        """Application-only clear, after a trusted Confirm click (Day 4).

        Never dispatch this method from MCP or a tool-supplied approval flag.
        The application caller must verify the approval before calling it.
        """
        with self.session.begin_nested():
            _, cart = self._cart(lock=True)
            return self._reset_cart(cart)

    def _reset_cart(self, cart: Cart | None) -> CartRead:
        """Internal reset for approved clearing or completed order placement.

        The caller must hold the user/cart locks. Never dispatch from MCP inputs.
        """
        if cart is None:
            return CartRead()
        rows = self._items(cart)
        changed = bool(rows) or any(getattr(cart, field) is not None for field in (
            "restaurant_id", "budget_limit", "budget_source", "eta_limit_minutes", "eta_source"))
        for row in rows.values():
            self.session.delete(row)
        self.session.flush()
        cart.restaurant_id = cart.budget_limit = cart.budget_source = None
        cart.eta_limit_minutes = cart.eta_source = None
        cart.budget_strict = False
        if changed:
            cart.version += 1
        self.session.flush()
        return CartRead(id=cart.id, version=cart.version)
