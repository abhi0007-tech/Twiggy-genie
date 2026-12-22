from contextlib import nullcontext
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

from fastapi import HTTPException
import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import IntegrityError

from backend.models import Cart, CartItem, Order, OrderConfirmation, OrderItem, OrderStatusHistory
from backend.schemas.checkout import PlaceOrderRequest
from backend.services import checkout
from backend.services.cart import CartError, command
from backend.tests.test_cart import cart_context, saved_state  # noqa: F401
from backend.tests.test_neon_constraints import db, schema_engine  # noqa: F401
from backend.tests.test_preview import confirmations, preview


@pytest.mark.parametrize("payload", [
    {}, {"acknowledged_warnings": []}, {"confirmation_id": str(uuid4())},
    {"confirmation_id": None, "acknowledged_warnings": []},
    {"confirmation_id": "not-a-uuid", "acknowledged_warnings": []},
    {"confirmation_id": str(uuid4()), "acknowledged_warnings": None},
    {"confirmation_id": str(uuid4()), "acknowledged_warnings": "HIGH_VALUE"},
    {"confirmation_id": str(uuid4()), "acknowledged_warnings": ["invented"]},
    *({"confirmation_id": str(uuid4()), "acknowledged_warnings": [], field: "untrusted"}
      for field in ("user_id", "address_id", "total", "items", "approved", "conversation_id")),
])
def test_place_requires_confirmation_and_explicit_typed_warning_codes(payload):
    with pytest.raises(CartError) as error:
        command(PlaceOrderRequest, payload)
    assert error.value.code == "INVALID_ARGUMENTS"


@pytest.mark.parametrize("code,expected", [("CONFIRMATION_NOT_FOUND", "CONFIRMATION_NOT_FOUND"),
    ("CONFIRMATION_EXPIRED", "CONFIRMATION_EXPIRED"), ("CONFIRMATION_USED", "CONFIRMATION_USED"),
    ("CONFIRMATION_STALE", "CART_CHANGED"), ("CONFIRMATION_SUPERSEDED", "CART_CHANGED")])
def test_no_order_construction_path_without_successful_confirmation_validation(monkeypatch, code, expected):
    session = SimpleNamespace(begin_nested=nullcontext)
    def invalid(*_):
        raise checkout.PreviewError(code, "Synthetic rejection", 409)
    def forbidden_order(*_args, **_kwargs):
        pytest.fail("Order construction occurred before confirmation validation.")
    monkeypatch.setattr(checkout, "validate_confirmation", invalid)
    monkeypatch.setattr(checkout, "Order", forbidden_order)
    with pytest.raises(CartError) as error:
        checkout.place_order(session, "synthetic-token", None,
                             {"confirmation_id": uuid4(), "acknowledged_warnings": []})
    assert error.value.code == expected


def place(context, identifier, acknowledgements=None, index=0):
    session, services, *_ = context
    service = services[index]
    return checkout.place_order(session, service._token, service.settings,
        {"confirmation_id": identifier, "acknowledged_warnings": acknowledgements or []},
        conversation_id=service.conversation_id)


def state(context):
    session, _, _, users, *_ = context
    ids = [user.id for user in users]
    return (saved_state(context), confirmations(context),
        list(session.execute(select(Order.__table__).where(Order.user_id.in_(ids)).order_by(Order.id))),
        list(session.execute(select(OrderItem.__table__).join(Order, Order.id == OrderItem.order_id)
                             .where(Order.user_id.in_(ids)).order_by(OrderItem.id))),
        list(session.execute(select(OrderStatusHistory.__table__).join(Order, Order.id == OrderStatusHistory.order_id)
                             .where(Order.user_id.in_(ids)).order_by(OrderStatusHistory.id))))


def reject(context, code, call):
    before = state(context)
    with pytest.raises(CartError) as error:
        call()
    assert error.value.code == code
    assert state(context) == before


def prepare(context):
    _, services, prefix, *_ = context
    services[0].add_item({"dish_id": prefix + "1", "quantity": 2, "budget_limit": 300, "eta_limit_minutes": 30})
    return preview(context)


@pytest.mark.neon
class TestPlaceOrder:
    def test_success_is_atomic_scoped_and_preserves_ordered_names_prices_and_address(self, cart_context, monkeypatch):
        session, services, prefix, users, profiles, addresses, _, restaurants, dishes = cart_context
        confirmation = prepare(cart_context)
        original = services[0].view_cart()
        other = services[1].add_item({"dish_id": prefix + "5", "quantity": 1})
        statements = []
        def capture(_conn, _cursor, statement, _parameters, _context, _many):
            statements.append(statement)
        def no_commit():
            pytest.fail("The service must not commit the caller's transaction.")
        event.listen(session.bind, "before_cursor_execute", capture)
        try:
            with monkeypatch.context() as patch:
                patch.setattr(session, "commit", no_commit)
                patch.setattr(services[0].__class__, "clear_cart", no_commit)
                result = place(cart_context, confirmation.confirmation_id)
        finally:
            event.remove(session.bind, "before_cursor_execute", capture)
        row = session.get(Order, result.order_id)
        consumed = session.get(OrderConfirmation, confirmation.confirmation_id)
        items = session.scalars(select(OrderItem).where(OrderItem.order_id == row.id)).all()
        history = session.scalars(select(OrderStatusHistory).where(OrderStatusHistory.order_id == row.id)).all()
        assert row.user_id == users[0].id and row.confirmation_id == confirmation.confirmation_id
        assert result.status == row.status == "PLACED" and result.total == row.total_amount == 200
        assert result.delivery_minutes == confirmation.delivery_minutes == 10
        assert row.restaurant_id == restaurants[0].id and row.restaurant_name == restaurants[0].name
        assert row.address_snapshot == consumed.address_snapshot and row.address_snapshot["id"] == str(addresses[0].id)
        assert consumed.used_at == row.created_at and consumed.created_at <= consumed.used_at < consumed.expires_at
        assert len(items) == len(history) == 1
        assert (items[0].dish_id, items[0].dish_id_snapshot, items[0].dish_name, items[0].quantity, items[0].unit_price) == (
            prefix + "1", prefix + "1", "Plain rice", 2, Decimal("100.00"))
        assert history[0].status == "PLACED" and history[0].created_at == row.created_at
        empty = services[0].view_cart()
        assert empty.id == original.id and empty.version == original.version + 1 and not empty.items
        assert empty.restaurant_id is empty.budget_limit is empty.budget_source is empty.eta_limit_minutes is empty.eta_source is None
        assert not empty.budget_strict and profiles[0].default_budget == 500
        assert services[1].view_cart() == other
        assert any("FROM order_confirmations" in sql and "FOR UPDATE" in sql for sql in statements)
        assert any("FROM dishes" in sql and "FOR SHARE" in sql for sql in statements)
        assert all("description" not in sql.lower() for sql in statements)
        reject(cart_context, "CONFIRMATION_USED", lambda: place(cart_context, confirmation.confirmation_id))
        dishes[0].name, dishes[0].price = "Changed synthetic dish", 125
        addresses[0].label = "Changed synthetic address"
        session.commit()
        session.refresh(items[0])
        session.refresh(row)
        assert items[0].dish_name == "Plain rice" and items[0].unit_price == 100
        assert row.address_snapshot == consumed.address_snapshot

    @pytest.mark.parametrize("failure", ["unknown", "foreign", "expired", "used", "changed", "superseded"])
    def test_confirmation_rejections_leave_every_table_unchanged(self, cart_context, monkeypatch, failure):
        session, services, prefix, *_ = cart_context
        confirmation = prepare(cart_context)
        identifier, index = confirmation.confirmation_id, 0
        code = {"unknown": "CONFIRMATION_NOT_FOUND", "foreign": "CONFIRMATION_NOT_FOUND",
                "expired": "CONFIRMATION_EXPIRED", "used": "CONFIRMATION_USED",
                "changed": "CART_CHANGED", "superseded": "CART_CHANGED"}[failure]
        if failure == "unknown":
            identifier = uuid4()
        elif failure == "foreign":
            index = 1
        elif failure == "expired":
            monkeypatch.setattr(checkout, "utc_now", lambda: confirmation.expires_at)
        elif failure == "used":
            row = session.get(OrderConfirmation, identifier)
            row.used_at = row.created_at
            session.commit()
        elif failure == "changed":
            services[0].update_item({"dish_id": prefix + "1", "quantity": 1})
        else:
            preview(cart_context)
        reject(cart_context, code, lambda: place(cart_context, identifier, index=index))

    @pytest.mark.parametrize("missing", ["OVER_DEFAULT_BUDGET", "HIGH_VALUE", "ALLERGEN_UNVERIFIED"])
    def test_every_stored_warning_requires_acknowledgement(self, cart_context, missing):
        session, services, prefix, _, profiles, *_ = cart_context
        profiles[0].allergens = ["sesame"]
        session.commit()
        services[0].add_item({"dish_id": prefix + "1", "quantity": 21, "budget_limit": 3000})
        confirmation = preview(cart_context)
        assert set(confirmation.warning_codes) == {"OVER_DEFAULT_BUDGET", "HIGH_VALUE", "ALLERGEN_UNVERIFIED"}
        partial = [code for code in confirmation.warning_codes if code != missing]
        reject(cart_context, "WARNINGS_NOT_ACKNOWLEDGED", lambda: place(cart_context, confirmation.confirmation_id, partial))
        result = place(cart_context, confirmation.confirmation_id, confirmation.warning_codes + [missing])
        assert result.total == 2100 and result.status == "PLACED"

    @pytest.mark.parametrize("change,code", [
        ("closed", "RESTAURANT_CLOSED"), ("city", "CITY_MISMATCH"), ("diet", "DIET_VIOLATION"),
        ("allergy", "ALLERGEN_VIOLATION"), ("chat_allergy", "ALLERGEN_VIOLATION"),
        ("over_budget", "BUDGET_EXCEEDED"), ("over_eta", "ETA_EXCEEDED"),
        ("price", "CART_CHANGED"), ("name", "CART_CHANGED"), ("address", "CART_CHANGED"),
        ("profile_budget", "CART_CHANGED"), ("new_unknown_allergy", "CART_CHANGED"),
    ])
    def test_current_rules_prices_and_snapshots_are_rechecked(self, cart_context, change, code):
        session, services, prefix, _, profiles, addresses, conversations, restaurants, dishes = cart_context
        services[0].add_item({"dish_id": prefix + "1", "quantity": 1, "budget_limit": 500, "eta_limit_minutes": 30})
        services[0].add_item({"dish_id": prefix + "3", "quantity": 1})
        confirmation = preview(cart_context)
        if change == "closed":
            restaurants[0].is_open = False
        elif change == "city":
            restaurants[0].city = "Delhi"
        elif change == "diet":
            profiles[0].diet = "veg"
        elif change == "allergy":
            profiles[0].allergens = ["egg"]
        elif change == "chat_allergy":
            conversations[0].chat_allergies = ["egg"]
        elif change == "over_budget":
            dishes[2].price = 450
        elif change == "over_eta":
            dishes[2].prep_minutes = 31
        elif change == "price":
            dishes[2].price = 155
        elif change == "name":
            dishes[2].name = "Changed name"
        elif change == "address":
            addresses[0].address_line = "Changed synthetic address"
        elif change == "profile_budget":
            profiles[0].default_budget = 400
        else:
            profiles[0].allergens = ["sesame"]
        session.commit()
        reject(cart_context, code, lambda: place(cart_context, confirmation.confirmation_id,
               ["OVER_DEFAULT_BUDGET", "HIGH_VALUE", "ALLERGEN_UNVERIFIED"]))

    def test_expiry_is_checked_again_after_rechecking(self, cart_context, monkeypatch):
        session, *_ = cart_context
        confirmation = prepare(cart_context)
        row = session.get(OrderConfirmation, confirmation.confirmation_id)
        times = iter([row.created_at, row.expires_at])
        monkeypatch.setattr(checkout, "utc_now", lambda: next(times))
        reject(cart_context, "CONFIRMATION_EXPIRED", lambda: place(cart_context, confirmation.confirmation_id))

    @pytest.mark.parametrize("stage", ["used", "order", "items", "history", "remove_items", "reset_limits"])
    def test_failure_after_each_write_rolls_back_everything_and_allows_retry(self, cart_context, monkeypatch, stage):
        session, *_ = cart_context
        confirmation = prepare(cart_context)
        before = state(cart_context)
        original_flush = session.flush
        fired = []
        def fail(*args, **kwargs):
            match = ((stage == "used" and any(isinstance(obj, OrderConfirmation) and obj.used_at is not None for obj in session.dirty))
                or (stage == "order" and any(isinstance(obj, Order) for obj in session.new))
                or (stage == "items" and any(isinstance(obj, OrderItem) for obj in session.new))
                or (stage == "history" and any(isinstance(obj, OrderStatusHistory) for obj in session.new))
                or (stage == "remove_items" and any(isinstance(obj, CartItem) for obj in session.deleted))
                or (stage == "reset_limits" and any(isinstance(obj, Cart) and obj.restaurant_id is None for obj in session.dirty)))
            original_flush(*args, **kwargs)
            if match:
                fired.append(stage)
                raise RuntimeError("Synthetic placement write failure")
        with monkeypatch.context() as patch:
            patch.setattr(session, "flush", fail)
            with pytest.raises(RuntimeError, match="Synthetic placement write failure"):
                place(cart_context, confirmation.confirmation_id)
        assert fired == [stage] and state(cart_context) == before
        assert place(cart_context, confirmation.confirmation_id).status == "PLACED"

    @pytest.mark.parametrize("identifier", [None, "unknown"])
    def test_database_also_forbids_order_rows_without_an_owned_confirmation(self, cart_context, identifier):
        session, _, _, users, _, _, _, restaurants, _ = cart_context
        before = state(cart_context)
        with pytest.raises(IntegrityError):
            with session.begin_nested():
                session.add(Order(user_id=users[0].id, confirmation_id=None if identifier is None else uuid4(),
                                  restaurant_id=restaurants[0].id, restaurant_name="Synthetic", address_snapshot={},
                                  total_amount=0, status="PLACED"))
                session.flush()
        assert state(cart_context) == before

    def test_missing_token_never_creates_an_order(self, cart_context):
        session, services, *_ = cart_context
        confirmation = prepare(cart_context)
        before = state(cart_context)
        with pytest.raises(HTTPException) as error:
            checkout.place_order(session, "", services[0].settings,
                {"confirmation_id": confirmation.confirmation_id, "acknowledged_warnings": []})
        assert error.value.status_code == 401 and state(cart_context) == before
