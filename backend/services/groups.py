"""Group orders: a shared draft from one restaurant that the host moves into their cart.

Every member's saved profile counts. The group's effective rules are the union of all
members' allergens and the strictest diet, checked with the catalogue's own
assess_dish. Moving to the cart goes through CartService.add_item, so the host's own
cart rules apply again on top; checkout is unchanged. Callers commit; each operation
runs in a savepoint and rolls back whole on a rejection.
"""
import secrets
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.auth import resolve_current_user
from backend.config import Settings
from backend.guardrails import assess_dish
from backend.models import Dish, Group, GroupItem, GroupMember, Restaurant, User, UserProfile
from backend.schemas.groups import GroupLineRead, GroupMemberRead, GroupRead, MovedLine, MoveToCartRead, SkippedLine
from backend.services.cart import CartError, CartService
from backend.services.catalogue import CatalogueError, restaurant_is_open, user_context

GROUP_LIFETIME = timedelta(hours=2)
MAX_LINE_QUANTITY = 20
# No 0/O or 1/I, so a code read aloud or typed is not misread.
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 6
# Strictest first: a member's stricter diet always wins.
DIET_ORDER = ("jain", "veg", "eggetarian", "nonveg")


class GroupError(CatalogueError):
    """Fixed-code group rejection, shown as {"detail": {"code", "message"}} like the cart's."""


MESSAGES = {
    "GROUP_NOT_FOUND": ("Group order not found.", 404),
    "ALREADY_IN_GROUP": ("You are already in an open group order.", 409),
    "GROUP_NOT_OPEN": ("This group order is no longer open.", 409),
    "NOT_GROUP_HOST": ("Only the host can do this.", 403),
    "HOST_CANNOT_LEAVE": ("The host cannot leave; close the group order instead.", 409),
    "CART_NOT_EMPTY": ("Empty your cart before moving the group order into it.", 409),
    "GROUP_EMPTY": ("The group order has no dishes yet.", 409),
    "GROUP_ITEM_NOT_FOUND": ("You have no such dish in this group order.", 404),
    "INVALID_QUANTITY": (f"Quantity must be a whole number from 0 to {MAX_LINE_QUANTITY}.", 422),
    "DISH_NOT_FOUND": ("Dish not found.", 404),
    "RESTAURANT_MISMATCH": ("A group order holds dishes from one restaurant only.", 409),
    "RESTAURANT_CLOSED": ("Restaurant is closed.", 409),
    "CITY_MISMATCH": ("Restaurant is outside the host's delivery city.", 409),
    "DIET_VIOLATION": ("This dish conflicts with the diet of someone in the group.", 409),
    "ALLERGEN_VIOLATION": ("This dish conflicts with an allergy of someone in the group.", 409),
}


def reject(code: str) -> None:
    message, status = MESSAGES[code]
    raise GroupError(code, message, status)


def strictest_diet(diets) -> str:
    present = set(diets)
    return next((diet for diet in DIET_ORDER if diet in present), "nonveg")


def new_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


class GroupService:
    def __init__(self, session: Session, token: str, settings: Settings, *, now: datetime | None = None):
        self.session = session
        self._token = token
        self.settings = settings
        self._now = now

    def now(self) -> datetime:
        return self._now or datetime.now(timezone.utc)

    # Identity, locking and lookups.

    def _user(self, *, lock: bool) -> User:
        user = resolve_current_user(self._token, self.session, self.settings)
        if lock:
            # Serializes this user's group changes, so "one open group" cannot race.
            self.session.execute(select(User.id).where(User.id == user.id).with_for_update()).one()
        return user

    def _is_open(self, group: Group) -> bool:
        return group.status == "OPEN" and group.expires_at > self.now()

    def _status(self, group: Group) -> str:
        # An expired group behaves as closed.
        return group.status if group.status != "OPEN" or self._is_open(group) else "CLOSED"

    def _open_group_id(self, user_id: UUID) -> UUID | None:
        return self.session.scalar(
            select(Group.id).join(GroupMember, GroupMember.group_id == Group.id)
            .where(GroupMember.user_id == user_id, Group.status == "OPEN", Group.expires_at > self.now())
            .order_by(Group.created_at.desc()).limit(1))

    def _member_group(self, user_id: UUID, group_id: UUID, *, lock: bool) -> Group:
        """The group if this user is a member; anyone else gets GROUP_NOT_FOUND."""
        statement = (select(Group).join(GroupMember, GroupMember.group_id == Group.id)
                     .where(Group.id == group_id, GroupMember.user_id == user_id)
                     .execution_options(populate_existing=True))
        if lock:
            statement = statement.with_for_update(of=Group)
        group = self.session.scalar(statement)
        if group is None:
            reject("GROUP_NOT_FOUND")
        return group

    def _members(self, group_id: UUID) -> list[GroupMember]:
        return list(self.session.scalars(select(GroupMember).where(GroupMember.group_id == group_id)
                                         .order_by(GroupMember.seat).execution_options(populate_existing=True)))

    def _items(self, group_id: UUID) -> list[GroupItem]:
        return list(self.session.scalars(select(GroupItem).where(GroupItem.group_id == group_id)
                                         .order_by(GroupItem.created_at, GroupItem.dish_id, GroupItem.id)
                                         .execution_options(populate_existing=True)))

    def _rules(self, members: list[GroupMember]) -> tuple[str, list[str]]:
        """The group's effective rules: the strictest diet and every member's allergens."""
        profiles = list(self.session.scalars(select(UserProfile).where(
            UserProfile.user_id.in_([member.user_id for member in members]))
            .execution_options(populate_existing=True)))
        allergens = sorted({allergen for profile in profiles for allergen in profile.allergens})
        return strictest_diet(profile.diet for profile in profiles), allergens

    def _safety(self, dish: Dish, rules: tuple[str, list[str]]):
        diet, allergens = rules
        return assess_dish(diet=diet, name=dish.name, veg_type=dish.veg_type, jain_friendly=dish.jain_friendly,
                           dish_allergens=dish.allergens, user_allergens=allergens)

    def _require_profile(self, user_id: UUID) -> None:
        if self.session.get(UserProfile, user_id, populate_existing=True) is None:
            raise GroupError("PROFILE_REQUIRED", "Save a profile before joining a group order.", 404)

    def _host_address(self, group: Group):
        return user_context(self.session, group.host_user_id, None)[1]

    def _clear_restaurant_if_empty(self, group: Group) -> None:
        self.session.flush()
        if not self._items(group.id):
            group.restaurant_id = None

    # Reads.

    def _read(self, group: Group, user_id: UUID) -> GroupRead:
        members = self._members(group.id)
        rules = self._rules(members)
        items = self._items(group.id)
        dishes = {dish.id: dish for dish in self.session.scalars(
            select(Dish).where(Dish.id.in_({item.dish_id for item in items})))} if items else {}
        restaurant = self.session.get(Restaurant, group.restaurant_id) if group.restaurant_id else None
        result, total = [], Decimal("0.00")
        for member in members:
            lines, subtotal = [], Decimal("0.00")
            for item in (item for item in items if item.user_id == member.user_id):
                dish = dishes[item.dish_id]
                safety = self._safety(dish, rules)
                blocked = safety.status == "blocked"
                line_total = dish.price * item.quantity
                lines.append(GroupLineRead(dish_id=dish.id, name=dish.name, quantity=item.quantity,
                                           line_total=line_total, blocked=blocked,
                                           blocked_reason=safety.reason_code if blocked else None))
                if not blocked:
                    subtotal += line_total
            total += subtotal
            result.append(GroupMemberRead(
                label="Host" if member.user_id == group.host_user_id else f"Guest {member.seat}",
                is_host=member.user_id == group.host_user_id, is_you=member.user_id == user_id,
                lines=lines, subtotal=subtotal))
        return GroupRead(id=group.id, status=self._status(group), code=group.code,
                         restaurant_id=group.restaurant_id, restaurant_name=restaurant.name if restaurant else None,
                         expires_at=group.expires_at, members=result, total=total)

    def current(self) -> GroupRead:
        user = self._user(lock=False)
        group_id = self._open_group_id(user.id)
        if group_id is None:
            reject("GROUP_NOT_FOUND")
        return self._read(self._member_group(user.id, group_id, lock=False), user.id)

    def get(self, group_id: UUID) -> GroupRead:
        user = self._user(lock=False)
        return self._read(self._member_group(user.id, group_id, lock=False), user.id)

    # Changes.

    def create(self) -> GroupRead:
        with self.session.begin_nested():
            user = self._user(lock=True)
            if self._open_group_id(user.id) is not None:
                reject("ALREADY_IN_GROUP")
            user_context(self.session, user.id, None)  # The host needs a profile and an address.
            code = new_code()
            while self.session.scalar(select(Group.id).where(Group.code == code)) is not None:
                code = new_code()
            now = self.now()
            group = Group(host_user_id=user.id, code=code, status="OPEN", created_at=now,
                          updated_at=now, expires_at=now + GROUP_LIFETIME)
            self.session.add(group)
            self.session.flush()
            self.session.add(GroupMember(group_id=group.id, user_id=user.id, seat=1, joined_at=now))
            self.session.flush()
            return self._read(group, user.id)

    def join(self, code: str) -> GroupRead:
        with self.session.begin_nested():
            user = self._user(lock=True)
            if self._open_group_id(user.id) is not None:
                reject("ALREADY_IN_GROUP")
            self._require_profile(user.id)
            code = code.strip().upper()
            group = None
            if len(code) == CODE_LENGTH:
                group = self.session.scalar(select(Group).where(Group.code == code)
                                            .with_for_update().execution_options(populate_existing=True))
            if group is None:
                reject("GROUP_NOT_FOUND")
            if not self._is_open(group):
                reject("GROUP_NOT_OPEN")
            seat = self.session.scalar(select(func.max(GroupMember.seat)).where(GroupMember.group_id == group.id))
            # Existing lines that now break someone's rules stay, shown as blocked and skipped on move.
            self.session.add(GroupMember(group_id=group.id, user_id=user.id, seat=(seat or 0) + 1, joined_at=self.now()))
            self.session.flush()
            return self._read(group, user.id)

    def set_item(self, group_id: UUID, dish_id: str, quantity: int) -> GroupRead:
        if isinstance(quantity, bool) or not isinstance(quantity, int) or not 0 <= quantity <= MAX_LINE_QUANTITY:
            reject("INVALID_QUANTITY")
        with self.session.begin_nested():
            user = self._user(lock=True)
            group = self._member_group(user.id, group_id, lock=True)
            if not self._is_open(group):
                reject("GROUP_NOT_OPEN")
            # A member changes only their own lines: the line is looked up by the caller's id.
            line = self.session.scalar(select(GroupItem).where(
                GroupItem.group_id == group.id, GroupItem.user_id == user.id, GroupItem.dish_id == dish_id))
            if quantity == 0:
                # Removing a dish you did not add is refused; other members' lines are never touched.
                if line is None:
                    reject("GROUP_ITEM_NOT_FOUND")
                self.session.delete(line)
                self._clear_restaurant_if_empty(group)
                self.session.flush()
                return self._read(group, user.id)
            dish = self.session.get(Dish, dish_id, populate_existing=True)
            if dish is None:
                reject("DISH_NOT_FOUND")
            others = [item for item in self._items(group.id) if line is None or item.id != line.id]
            if others and group.restaurant_id != dish.restaurant_id:
                reject("RESTAURANT_MISMATCH")
            restaurant = self.session.get(Restaurant, dish.restaurant_id, populate_existing=True)
            if restaurant.city != self._host_address(group).city:
                reject("CITY_MISMATCH")
            if not restaurant_is_open(restaurant.is_open, restaurant.open_hours, self.settings.check_opening_hours):
                reject("RESTAURANT_CLOSED")
            safety = self._safety(dish, self._rules(self._members(group.id)))
            if safety.status == "blocked":
                reject(safety.reason_code)
            group.restaurant_id = dish.restaurant_id
            if line is None:
                self.session.add(GroupItem(group_id=group.id, user_id=user.id, dish_id=dish.id, quantity=quantity))
            else:
                line.quantity = quantity
            self.session.flush()
            return self._read(group, user.id)

    def leave(self, group_id: UUID) -> None:
        with self.session.begin_nested():
            user = self._user(lock=True)
            group = self._member_group(user.id, group_id, lock=True)
            if group.host_user_id == user.id:
                reject("HOST_CANNOT_LEAVE")
            if not self._is_open(group):
                reject("GROUP_NOT_OPEN")
            member = self.session.get(GroupMember, (group.id, user.id))
            self.session.delete(member)  # Their lines go with them (ON DELETE CASCADE).
            self._clear_restaurant_if_empty(group)
            self.session.flush()

    def _host_group(self, group_id: UUID) -> tuple[User, Group]:
        user = self._user(lock=True)
        group = self._member_group(user.id, group_id, lock=True)
        if group.host_user_id != user.id:
            reject("NOT_GROUP_HOST")
        if not self._is_open(group):
            reject("GROUP_NOT_OPEN")
        return user, group

    def close(self, group_id: UUID) -> GroupRead:
        with self.session.begin_nested():
            user, group = self._host_group(group_id)
            group.status = "CLOSED"
            self.session.flush()
            return self._read(group, user.id)

    def move_to_cart(self, group_id: UUID) -> MoveToCartRead:
        """Add the group's unblocked lines to the host's empty cart, one dish at a time.

        Each add is CartService.add_item with the host's own token, so every cart rule
        applies again. A dish the cart refuses is skipped with its code; the rest still
        go in. The group becomes MOVED once at least one dish is in the cart.
        """
        with self.session.begin_nested():
            user, group = self._host_group(group_id)
            cart = CartService(self.session, self._token, self.settings)
            if cart.view_cart().items:
                reject("CART_NOT_EMPTY")
            view = self._read(group, user.id)
            lines = [line for member in view.members for line in member.lines]
            if not lines:
                reject("GROUP_EMPTY")
            skipped = [SkippedLine(dish_name=line.name, reason=line.blocked_reason) for line in lines if line.blocked]
            wanted: dict[str, tuple[str, int]] = {}
            for line in lines:
                if not line.blocked:
                    name, count = wanted.get(line.dish_id, (line.name, 0))
                    wanted[line.dish_id] = (name, count + line.quantity)
            added = []
            for dish_id, (name, quantity) in wanted.items():
                try:
                    cart.add_item({"dish_id": dish_id, "quantity": quantity})
                except CartError as error:
                    skipped.append(SkippedLine(dish_name=name, reason=error.code))
                else:
                    added.append(MovedLine(dish_id=dish_id, name=name, quantity=quantity))
            if added:
                group.status = "MOVED"
            self.session.flush()
            return MoveToCartRead(added=added, skipped=skipped)
