from datetime import datetime, timezone
from decimal import Decimal
from secrets import token_urlsafe
from uuid import uuid4

from fastapi import HTTPException
import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from backend.auth import create_access_token
from backend.config import Settings
from backend.models import Address, Cart, CartItem, Conversation, Dish, Restaurant, User, UserProfile
from backend.schemas.cart import AddCartItem, UpdateCartConstraints
from backend.services.cart import MAX_LINE_QUANTITY, CartError, CartService, command


@pytest.mark.parametrize("quantity", [0, -1, True, False, 1.5, 1.0, "2", None, 2147483648])
def test_quantities_are_strict_positive_whole_numbers(quantity):
    with pytest.raises(CartError) as error:
        command(AddCartItem, {"dish_id": "D0001", "quantity": quantity})
    assert error.value.code == "INVALID_QUANTITY"


@pytest.mark.parametrize("extra", ["user_id", "cart_id", "city", "allergens", "budget_source", "eta_source"])
def test_command_accepts_no_identity_or_policy_overrides(extra):
    with pytest.raises(CartError) as error:
        command(AddCartItem, {"dish_id": "D0001", "quantity": 1, extra: "untrusted"})
    assert error.value.code == "INVALID_ARGUMENTS"


@pytest.mark.parametrize("field,value", [("budget_limit", -1), ("budget_limit", "NaN"),
    ("budget_limit", Decimal("1.001")), ("eta_limit_minutes", 0), ("eta_limit_minutes", -1),
    ("eta_limit_minutes", True), ("eta_limit_minutes", 1.5), ("eta_limit_minutes", "20")])
def test_limit_validation(field, value):
    with pytest.raises(CartError) as error:
        command(AddCartItem, {"dish_id": "D0001", "quantity": 1, field: value})
    assert error.value.code == "INVALID_ARGUMENTS"


@pytest.mark.parametrize("limits", [{}, {"budget_limit": None}, {"eta_limit_minutes": None},
                                    {"budget_limit": None, "eta_limit_minutes": None}])
def test_update_constraints_requires_a_limit(limits):
    with pytest.raises(CartError) as error:
        command(UpdateCartConstraints, limits)
    assert error.value.code == "INVALID_ARGUMENTS"


@pytest.fixture
def cart_context(db):
    settings = Settings(_env_file=None, jwt_secret=token_urlsafe(48))
    with Session(bind=db, join_transaction_mode="create_savepoint", expire_on_commit=False) as session:
        users = [User(), User()]
        session.add_all(users)
        session.flush()
        profiles = [UserProfile(user_id=user.id, diet="nonveg", allergens=[], default_budget=500) for user in users]
        addresses = [Address(user_id=user.id, city="Pune", lat=0, lng=0,
                             created_at=datetime(2020, 1, 1, tzinfo=timezone.utc)) for user in users]
        conversations = [Conversation(user_id=user.id, chat_allergies=[]) for user in users]
        session.add_all(profiles + addresses + conversations)
        prefix = "TCT" + uuid4().hex[:12]
        restaurants = []
        for suffix, city, opened in (("A", "Pune", True), ("B", "Pune", True),
                                      ("C", "Delhi", True), ("D", "Pune", False)):
            restaurants.append(Restaurant(id=prefix + suffix, name=prefix + suffix, city=city,
                description="SYNTHETIC_DESCRIPTION_DO_NOT_EXPOSE", cuisine="Indian", lat=0, lng=0,
                rating=4, open_hours="10:00-23:00", is_open=opened, price_band=1))
        session.add_all(restaurants)
        session.flush()
        dishes = []
        for suffix, restaurant, name, veg, jain, allergens, price, prep in (
            ("1", 0, "Plain rice", "veg", True, [], 100, 10),
            ("2", 0, "Peanut rice", "veg", False, ["peanut"], 200, 20),
            ("3", 0, "Egg curry", "egg", False, ["egg"], 150, 30),
            ("4", 0, "Sesame fish", "nonveg", False, [], 300, 40),
            ("5", 1, "Another restaurant rice", "veg", True, [], 50, 5),
            ("6", 2, "Other city rice", "veg", True, [], 50, 5),
            ("7", 3, "Closed restaurant rice", "veg", True, [], 50, 5),
        ):
            dishes.append(Dish(id=prefix + suffix, restaurant_id=restaurants[restaurant].id,
                name=name, veg_type=veg, jain_friendly=jain, allergens=allergens, spice_level=0,
                price=price, prep_minutes=prep, rating=4))
        session.add_all(dishes)
        session.commit()
        services = [CartService(session, create_access_token(user.id, settings), settings,
                                conversation_id=conversation.id)
                    for user, conversation in zip(users, conversations)]
        yield session, services, prefix, users, profiles, addresses, conversations, restaurants, dishes


def saved_state(context):
    session, _, _, users, *_ = context
    session.flush()
    return (
        list(session.execute(select(Cart.__table__).where(Cart.user_id.in_([user.id for user in users])).order_by(Cart.user_id))),
        list(session.execute(select(CartItem.__table__).join(Cart, Cart.id == CartItem.cart_id)
                             .where(Cart.user_id.in_([user.id for user in users])).order_by(CartItem.cart_id, CartItem.dish_id))),
    )


def rejected(context, code, call):
    before = saved_state(context)
    with pytest.raises(CartError) as error:
        call()
    assert error.value.code == code
    assert saved_state(context) == before


@pytest.mark.neon
class TestCartService:
    def test_add_merge_update_remove_versions_and_noop(self, cart_context):
        session, services, prefix, *_ = cart_context
        cart = services[0]
        assert cart.view_cart().id is None
        first = cart.add_item({"dish_id": prefix + "1", "quantity": 1})
        assert first.version == 1 and first.total == 100
        session.commit()
        merged = cart.add_item({"dish_id": prefix + "1", "quantity": 2})
        assert merged.id == first.id and merged.version == 2
        assert merged.items[0].quantity == 3 and merged.total == 300
        changed = cart.update_item({"dish_id": prefix + "1", "quantity": 2})
        assert changed.version == 3 and changed.total == 200
        assert cart.update_item({"dish_id": prefix + "1", "quantity": 2}).version == 3
        empty = cart.remove_item({"dish_id": prefix + "1"})
        assert empty.version == 4 and not empty.items and empty.total == 0
        assert cart.recheck().version == 4

    def test_users_and_carts_are_isolated_with_real_tokens(self, cart_context):
        session, services, prefix, users, *_ = cart_context
        first = services[0].add_item({"dish_id": prefix + "1", "quantity": 1})
        second = services[1].add_item({"dish_id": prefix + "5", "quantity": 2})
        assert first.id != second.id
        before = services[1].view_cart().model_dump()
        services[0].clear_cart()
        assert services[1].view_cart().model_dump() == before
        rejected(cart_context, "CART_ITEM_NOT_FOUND", lambda: services[0].remove_item({"dish_id": prefix + "5"}))
        assert len(session.scalars(select(Cart).where(Cart.user_id.in_([u.id for u in users]))).all()) == 2

    @pytest.mark.parametrize("suffix,code", [("6", "CITY_MISMATCH"), ("7", "RESTAURANT_CLOSED"),
                                           ("missing", "DISH_NOT_FOUND")])
    def test_failed_first_add_creates_no_cart(self, cart_context, suffix, code):
        _, services, prefix, *_ = cart_context
        rejected(cart_context, code, lambda: services[0].add_item({"dish_id": prefix + suffix, "quantity": 1}))
        assert services[0].view_cart().id is None

    def test_nonempty_cart_rejects_switch_and_empty_cart_can_switch_with_limits(self, cart_context):
        _, services, prefix, *_ = cart_context
        cart = services[0]
        cart.add_item({"dish_id": prefix + "1", "quantity": 1, "budget_limit": 300, "eta_limit_minutes": 30})
        rejected(cart_context, "RESTAURANT_MISMATCH", lambda: cart.add_item({"dish_id": prefix + "5", "quantity": 1}))
        rejected(cart_context, "CITY_MISMATCH", lambda: cart.add_item({"dish_id": prefix + "6", "quantity": 1}))
        rejected(cart_context, "RESTAURANT_CLOSED", lambda: cart.add_item({"dish_id": prefix + "7", "quantity": 1}))
        rejected(cart_context, "RESTAURANT_MISMATCH", lambda: cart.replace_item({"dish_id": prefix + "1", "replacement_dish_id": prefix + "5"}))
        empty = cart.remove_item({"dish_id": prefix + "1"})
        assert empty.restaurant_id == prefix + "A"
        assert (empty.budget_limit, empty.budget_source, empty.budget_strict, empty.eta_limit_minutes, empty.eta_source) == (300, "request", True, 30, "request")
        switched = cart.add_item({"dish_id": prefix + "5", "quantity": 1})
        assert switched.id == empty.id and switched.version == empty.version + 1
        assert switched.restaurant_id == prefix + "B" and switched.items[0].dish_id == prefix + "5"
        assert (switched.budget_limit, switched.budget_source, switched.budget_strict,
                switched.eta_limit_minutes, switched.eta_source) == (300, "request", True, 30, "request")

    def test_application_clear_resets_limits_separately(self, cart_context):
        _, services, prefix, *_ = cart_context
        cart = services[0]
        before = cart.add_item({"dish_id": prefix + "1", "quantity": 1,
                               "budget_limit": 300, "eta_limit_minutes": 30})
        cleared = cart.clear_cart()
        assert cleared.version == before.version + 1 and cleared.restaurant_id is None
        assert cleared.budget_limit is cleared.budget_source is cleared.eta_limit_minutes is cleared.eta_source is None
        assert not cleared.budget_strict and not cleared.items
        assert cart.add_item({"dish_id": prefix + "5", "quantity": 1}).restaurant_id == prefix + "B"

    @pytest.mark.parametrize("limits,quantity,code", [
        ({"budget_limit": 100}, 3, "BUDGET_EXCEEDED"),
        ({"eta_limit_minutes": 10}, 1, "ETA_EXCEEDED"),
    ])
    def test_empty_switch_still_enforces_retained_limits(self, cart_context, limits, quantity, code):
        session, services, prefix, _, _, _, _, _, dishes = cart_context
        cart = services[0]
        cart.add_item({"dish_id": prefix + "1", "quantity": 1, **limits})
        empty = cart.remove_item({"dish_id": prefix + "1"})
        dishes[4].prep_minutes = 20
        session.commit()
        rejected(cart_context, code, lambda: cart.add_item({"dish_id": prefix + "5", "quantity": quantity}))
        assert cart.view_cart().model_dump() == empty.model_dump()

    def test_empty_switch_keeps_soft_profile_budget(self, cart_context):
        _, services, prefix, *_ = cart_context
        cart = services[0]
        cart.add_item({"dish_id": prefix + "1", "quantity": 1})
        cart.remove_item({"dish_id": prefix + "1"})
        switched = cart.add_item({"dish_id": prefix + "5", "quantity": 11})
        assert switched.budget_limit == 500 and switched.budget_source == "profile" and not switched.budget_strict
        assert switched.warning_codes == ["PROFILE_BUDGET_EXCEEDED"]

    def test_constraints_only_tighten_atomically_and_preserve_items(self, cart_context):
        _, services, prefix, *_ = cart_context
        cart = services[0]
        before = cart.add_item({"dish_id": prefix + "1", "quantity": 1})
        tightened = cart.update_constraints({"budget_limit": 300, "eta_limit_minutes": 30})
        assert tightened.items == before.items and tightened.version == before.version + 1
        assert tightened.budget_limit == 300 and tightened.budget_strict and tightened.budget_source == "request"
        assert tightened.eta_limit_minutes == 30 and tightened.eta_source == "request"
        assert cart.update_constraints({"budget_limit": 300}).version == tightened.version
        for request, code in (({"budget_limit": 301}, "LIMIT_LOOSENING_NOT_ALLOWED"),
                              ({"eta_limit_minutes": 31}, "LIMIT_LOOSENING_NOT_ALLOWED"),
                              ({"budget_limit": 99, "eta_limit_minutes": 20}, "BUDGET_EXCEEDED"),
                              ({"budget_limit": 200, "eta_limit_minutes": 9}, "ETA_EXCEEDED")):
            rejected(cart_context, code, lambda: cart.update_constraints(request))
        assert cart.view_cart().model_dump() == tightened.model_dump()

    def test_constraints_work_before_first_add_and_survive_last_removal(self, cart_context):
        _, services, prefix, *_ = cart_context
        cart = services[0]
        limits = cart.update_constraints({"budget_limit": 100, "eta_limit_minutes": 20})
        assert limits.version == 1 and not limits.items and limits.restaurant_id is None
        added = cart.add_item({"dish_id": prefix + "1", "quantity": 1})
        empty = cart.remove_item({"dish_id": prefix + "1"})
        assert empty.version == added.version + 1 and not empty.items
        assert (empty.budget_limit, empty.budget_source, empty.budget_strict,
                empty.eta_limit_minutes, empty.eta_source) == (100, "request", True, 20, "request")

    def test_profile_budget_warns_and_requests_are_hard(self, cart_context):
        _, services, prefix, *_ = cart_context
        cart = services[0]
        soft = cart.add_item({"dish_id": prefix + "1", "quantity": 6})
        assert soft.total == 600 and soft.budget_source == "profile" and not soft.budget_strict
        assert soft.warning_codes == ["PROFILE_BUDGET_EXCEEDED"]
        rejected(cart_context, "BUDGET_EXCEEDED", lambda: cart.update_item({"dish_id": prefix + "1", "quantity": 6, "budget_limit": 500}))
        hard = cart.update_item({"dish_id": prefix + "1", "quantity": 5, "budget_limit": 500})
        assert hard.budget_strict and hard.budget_source == "request" and not hard.warning_codes
        rejected(cart_context, "BUDGET_EXCEEDED", lambda: cart.add_item({"dish_id": prefix + "1", "quantity": 1}))
        rejected(cart_context, "BUDGET_EXCEEDED", lambda: cart.replace_item({"dish_id": prefix + "1", "replacement_dish_id": prefix + "2"}))

    def test_first_explicit_request_is_used_instead_of_profile_default(self, cart_context):
        _, services, prefix, *_ = cart_context
        result = services[0].add_item({"dish_id": prefix + "1", "quantity": 6, "budget_limit": 700})
        assert result.budget_limit == 700 and result.budget_strict and result.budget_source == "request"

    @pytest.mark.parametrize("operation", ["add_item", "update_item", "replace_item"])
    @pytest.mark.parametrize("field,value", [("budget_limit", 301), ("eta_limit_minutes", 31)])
    def test_limits_cannot_be_loosened_and_failed_changes_preserve_version(self, cart_context, operation, field, value):
        _, services, prefix, *_ = cart_context
        cart = services[0]
        cart.add_item({"dish_id": prefix + "1", "quantity": 1, "budget_limit": 300, "eta_limit_minutes": 30})
        data = {"dish_id": prefix + "1", "quantity": 1, field: value}
        if operation == "replace_item":
            data["replacement_dish_id"] = prefix + "2"
        rejected(cart_context, "LIMIT_LOOSENING_NOT_ALLOWED", lambda: getattr(cart, operation)(data))

    def test_limits_tighten_with_add_and_update_and_survive_omitted_values(self, cart_context):
        _, services, prefix, *_ = cart_context
        cart = services[0]
        cart.add_item({"dish_id": prefix + "1", "quantity": 1, "budget_limit": 500, "eta_limit_minutes": 40})
        changed = cart.add_item({"dish_id": prefix + "2", "quantity": 1, "budget_limit": 400, "eta_limit_minutes": 30})
        assert changed.version == 2 and changed.budget_limit == 400 and changed.eta_limit_minutes == 30
        changed = cart.update_item({"dish_id": prefix + "1", "quantity": 1, "budget_limit": 300, "eta_limit_minutes": 20})
        assert changed.version == 3 and changed.budget_limit == 300 and changed.eta_limit_minutes == 20
        changed = cart.update_item({"dish_id": prefix + "1", "quantity": 1, "budget_limit": None, "eta_limit_minutes": None})
        assert changed.version == 3 and changed.budget_limit == 300 and changed.eta_limit_minutes == 20

    def test_eta_is_longest_prep_plus_travel_and_uses_selected_owned_address(self, cart_context):
        session, services, prefix, users, _, addresses, *_ = cart_context
        cart = services[0]
        cart.add_item({"dish_id": prefix + "1", "quantity": 2, "eta_limit_minutes": 30})
        result = cart.add_item({"dish_id": prefix + "3", "quantity": 1})
        assert result.delivery_minutes == 30  # Not sum(10 + 30), nor quantity * prep.
        rejected(cart_context, "ETA_EXCEEDED", lambda: cart.replace_item({"dish_id": prefix + "1", "replacement_dish_id": prefix + "4"}))
        rejected(cart_context, "ETA_EXCEEDED", lambda: cart.update_item({"dish_id": prefix + "1", "quantity": 1, "eta_limit_minutes": 29}))
        selected = Address(user_id=users[0].id, city="Pune", lat=0, lng=1)
        session.add(selected)
        session.commit()
        far = CartService(session, cart._token, cart.settings, address_id=selected.id)
        assert far.view_cart().delivery_minutes == pytest.approx(30 + 111.1950802335 * 60 / 25)
        rejected(cart_context, "ETA_EXCEEDED", far.recheck)
        foreign = CartService(session, cart._token, cart.settings, address_id=addresses[1].id)
        rejected(cart_context, "ADDRESS_NOT_FOUND", foreign.recheck)

    @pytest.mark.parametrize("diet,suffix", [("veg", "3"), ("eggetarian", "4"), ("jain", "2")])
    def test_diets_apply_to_add_replace_and_recheck(self, cart_context, diet, suffix):
        session, services, prefix, _, profiles, *_ = cart_context
        cart = services[0]
        cart.add_item({"dish_id": prefix + suffix, "quantity": 1})
        profiles[0].diet = diet
        session.commit()
        rejected(cart_context, "DIET_VIOLATION", cart.recheck)
        rejected(cart_context, "DIET_VIOLATION", lambda: cart.add_item({"dish_id": prefix + "1", "quantity": 1}))
        cart.replace_item({"dish_id": prefix + suffix, "replacement_dish_id": prefix + "1"})
        rejected(cart_context, "DIET_VIOLATION", lambda: cart.replace_item({"dish_id": prefix + "1", "replacement_dish_id": prefix + suffix}))

    def test_profile_and_chat_allergies_are_combined_and_other_user_chat_is_hidden(self, cart_context):
        session, services, prefix, _, profiles, _, conversations, *_ = cart_context
        cart = services[0]
        cart.add_item({"dish_id": prefix + "2", "quantity": 1})
        conversations[0].chat_allergies = ["peanuts"]
        profiles[0].allergens = ["egg"]
        session.commit()
        rejected(cart_context, "ALLERGEN_VIOLATION", cart.recheck)
        rejected(cart_context, "ALLERGEN_VIOLATION", lambda: cart.replace_item({"dish_id": prefix + "2", "replacement_dish_id": prefix + "3"}))
        cart.replace_item({"dish_id": prefix + "2", "replacement_dish_id": prefix + "1"})
        rejected(cart_context, "ALLERGEN_VIOLATION", lambda: cart.add_item({"dish_id": prefix + "2", "quantity": 1}))
        foreign = CartService(session, cart._token, cart.settings, conversation_id=conversations[1].id)
        rejected(cart_context, "CONVERSATION_NOT_FOUND", foreign.recheck)
        assert services[1].add_item({"dish_id": prefix + "2", "quantity": 1}).items[0].safety.status == "eligible"

    def test_unknown_allergies_stay_unverified_and_fish_name_is_blocked(self, cart_context):
        session, services, prefix, _, profiles, *_ = cart_context
        profiles[0].allergens = ["sesame"]
        session.commit()
        result = services[0].add_item({"dish_id": prefix + "1", "quantity": 1})
        assert result.items[0].safety.status == "unverified" and "UNKNOWN_ALLERGEN" in result.warning_codes
        rejected(cart_context, "ALLERGEN_VIOLATION", lambda: services[0].add_item({"dish_id": prefix + "4", "quantity": 1}))
        profiles[0].allergens = ["seafood"]
        session.commit()
        rejected(cart_context, "ALLERGEN_VIOLATION", lambda: services[0].add_item({"dish_id": prefix + "4", "quantity": 1}))

    def test_replace_merges_existing_target_and_keeps_limits(self, cart_context):
        _, services, prefix, *_ = cart_context
        cart = services[0]
        cart.add_item({"dish_id": prefix + "1", "quantity": 2, "budget_limit": 1000, "eta_limit_minutes": 40})
        cart.add_item({"dish_id": prefix + "2", "quantity": 1})
        replaced = cart.replace_item({"dish_id": prefix + "1", "replacement_dish_id": prefix + "2"})
        assert replaced.version == 3 and len(replaced.items) == 1 and replaced.items[0].quantity == 3
        assert replaced.total == 600 and replaced.budget_limit == 1000 and replaced.eta_limit_minutes == 40

    def test_storage_failure_after_flush_rolls_back_items_limits_and_version(self, cart_context, monkeypatch):
        session, services, prefix, *_ = cart_context
        cart = services[0]
        cart.add_item({"dish_id": prefix + "1", "quantity": 1})
        before = saved_state(cart_context)
        real_flush = session.flush
        def fail_item_write(*args, **kwargs):
            if any(isinstance(row, CartItem) for row in session.new):
                real_flush(*args, **kwargs)
                raise RuntimeError("Synthetic item-write failure")
            return real_flush(*args, **kwargs)
        with monkeypatch.context() as patch:
            patch.setattr(session, "flush", fail_item_write)
            with pytest.raises(RuntimeError, match="Synthetic item-write failure"):
                cart.replace_item({"dish_id": prefix + "1", "replacement_dish_id": prefix + "2", "budget_limit": 300})
        assert saved_state(cart_context) == before

    def test_recheck_prices_availability_city_and_clear_without_profile(self, cart_context):
        session, services, prefix, users, profiles, _, _, restaurants, dishes = cart_context
        cart = services[0]
        cart.add_item({"dish_id": prefix + "1", "quantity": 1, "budget_limit": 150})
        dishes[0].price = Decimal("200")
        session.commit()
        rejected(cart_context, "BUDGET_EXCEEDED", cart.recheck)
        dishes[0].price = Decimal("100")
        restaurants[0].is_open = False
        session.commit()
        rejected(cart_context, "RESTAURANT_CLOSED", cart.recheck)
        restaurants[0].is_open = True
        restaurants[0].city = "Delhi"
        session.commit()
        rejected(cart_context, "CITY_MISMATCH", cart.recheck)
        session.delete(profiles[0])
        session.commit()
        assert cart.clear_cart().items == []

    @pytest.mark.parametrize("token", ["", "not-a-token"])
    def test_invalid_tokens_cannot_read_or_change_carts(self, cart_context, token):
        session, _, prefix, *_ = cart_context
        before = saved_state(cart_context)
        service = CartService(session, token, Settings(_env_file=None, jwt_secret=token_urlsafe(48)))
        for call in (service.view_cart, service.clear_cart,
                     lambda: service.add_item({"dish_id": prefix + "1", "quantity": 1})):
            with pytest.raises(HTTPException) as error:
                call()
            assert error.value.status_code == 401
        assert saved_state(cart_context) == before

    def test_no_descriptions_in_cart_queries_or_responses(self, cart_context):
        session, services, prefix, *_ = cart_context
        statements = []
        def capture(_connection, _cursor, statement, _parameters, _context, _many):
            statements.append(statement)
        event.listen(session.bind, "before_cursor_execute", capture)
        try:
            result = services[0].add_item({"dish_id": prefix + "1", "quantity": 21})
        finally:
            event.remove(session.bind, "before_cursor_execute", capture)
        assert "HIGH_TOTAL" in result.warning_codes
        assert all("description" not in statement.lower() for statement in statements)
        assert "description" not in result.model_dump_json().lower()

    @pytest.mark.parametrize("limits,code", [({"budget_limit": 0}, "BUDGET_EXCEEDED"),
                                            ({"eta_limit_minutes": 9}, "ETA_EXCEEDED")])
    def test_first_hard_limit_failure_writes_nothing(self, cart_context, limits, code):
        _, services, prefix, *_ = cart_context
        rejected(cart_context, code, lambda: services[0].add_item({"dish_id": prefix + "1", "quantity": 1, **limits}))
        assert services[0].view_cart().id is None

    def test_invalid_quantity_and_missing_items_never_change_cart(self, cart_context):
        _, services, prefix, *_ = cart_context
        cart = services[0]
        cart.add_item({"dish_id": prefix + "1", "quantity": 1})
        for operation in (cart.add_item, cart.update_item):
            rejected(cart_context, "INVALID_QUANTITY", lambda: operation({"dish_id": prefix + "1", "quantity": 0}))
        rejected(cart_context, "CART_ITEM_NOT_FOUND", lambda: cart.update_item({"dish_id": prefix + "2", "quantity": 1}))
        rejected(cart_context, "DISH_NOT_FOUND", lambda: cart.replace_item({"dish_id": prefix + "1", "replacement_dish_id": prefix + "missing"}))

    def test_a_cart_line_holds_at_most_fifty_of_one_dish(self, cart_context):
        _, services, prefix, *_ = cart_context
        cart = services[0]
        assert MAX_LINE_QUANTITY == 50
        assert [i.quantity for i in cart.add_item({"dish_id": prefix + "1", "quantity": 50}).items] == [50]
        rejected(cart_context, "INVALID_QUANTITY", lambda: cart.add_item({"dish_id": prefix + "1", "quantity": 1}))
        rejected(cart_context, "INVALID_QUANTITY", lambda: cart.update_item({"dish_id": prefix + "1", "quantity": 51}))
        assert [i.quantity for i in cart.update_item({"dish_id": prefix + "1", "quantity": 30}).items] == [30]
        rejected(cart_context, "INVALID_QUANTITY", lambda: cart.add_item({"dish_id": prefix + "1", "quantity": 21}))
        rejected(cart_context, "INVALID_QUANTITY", lambda: cart.replace_item(
            {"dish_id": prefix + "1", "replacement_dish_id": prefix + "3", "quantity": 51}))
        for bad in (0, -1):
            rejected(cart_context, "INVALID_QUANTITY", lambda: cart.update_item({"dish_id": prefix + "1", "quantity": bad}))
        with pytest.raises(CartError) as error:
            cart.add_item({"dish_id": prefix + "1", "quantity": 51})
        assert error.value.status_code == 422 and "50" in str(error.value)

    def test_optional_hours_are_enforced_and_removal_can_repair_unsafe_cart(self, cart_context, monkeypatch):
        session, services, prefix, _, profiles, *_ = cart_context
        cart = services[0]
        cart.add_item({"dish_id": prefix + "2", "quantity": 1})
        from backend.services import catalogue
        class FrozenDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime(2026, 12, 21, 0, tzinfo=timezone.utc)
        monkeypatch.setattr(catalogue, "datetime", FrozenDatetime)
        cart.settings.check_opening_hours = True
        rejected(cart_context, "RESTAURANT_CLOSED", cart.recheck)
        cart.settings.check_opening_hours = False
        profiles[0].allergens = ["peanuts"]
        session.commit()
        assert cart.view_cart().items[0].safety.status == "blocked"
        removed = cart.remove_item({"dish_id": prefix + "2"})
        assert not removed.items and removed.budget_limit == 500
        cleared = cart.clear_cart()
        assert cleared.budget_limit is None
        assert cart.clear_cart().version == cleared.version
