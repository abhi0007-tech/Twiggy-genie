from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import delete, func, inspect, select, update
from sqlalchemy.exc import IntegrityError

from backend import models as m
from backend.config import Settings
from backend.database import Base, create_database_engine, get_database_url
from backend.tests.test_schema import EXPECTED_TABLES


pytestmark = pytest.mark.neon


@pytest.fixture(scope="module")
def schema_engine(request):
    if not request.config.getoption("--run-neon"):
        pytest.skip("Use --run-neon for development database constraint tests.")
    engine = None
    failure = None
    try:
        settings = Settings()
        if settings.app_env != "development":
            failure = "Constraint tests require APP_ENV=development."
        elif not get_database_url(settings).host.lower().endswith(".neon.tech"):
            failure = "Constraint tests require a Neon hostname. Connection details are hidden."
        else:
            engine = create_database_engine(settings)
            with engine.connect() as connection:
                if not EXPECTED_TABLES.issubset(inspect(connection).get_table_names()):
                    failure = "Apply the reviewed initial migration before running constraint tests."
    except Exception:
        failure = "Cannot connect to the development database; connection details are hidden."
    if failure:
        if engine is not None:
            engine.dispose()
        pytest.fail(failure, pytrace=False)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def db(schema_engine):
    # Every test owns an outer transaction. Even successful writes are rolled back.
    with schema_engine.connect() as connection:
        transaction = connection.begin()
        try:
            yield connection
        finally:
            transaction.rollback()


def insert(db, model, **values):
    return db.execute(model.__table__.insert().values(**values))


@pytest.fixture
def sample(db):
    user, other_user, address, other_address, cart = (uuid4() for _ in range(5))
    suffix = uuid4().hex[:20]
    restaurant, other_restaurant, dish, other_dish = (prefix + suffix for prefix in ("TR", "TX", "TD", "TY"))
    insert(db, m.User, id=user)
    insert(db, m.User, id=other_user)
    restaurant_values = dict(
        name="Synthetic restaurant", city="Pune", cuisine="Test", description="Untrusted test data",
        lat=Decimal("18.520400"), lng=Decimal("73.856700"), rating=Decimal("4.0"),
        open_hours="18:00-02:00", is_open=True, price_band=2,
    )
    insert(db, m.Restaurant, id=restaurant, **restaurant_values)
    insert(db, m.Restaurant, id=other_restaurant, **restaurant_values)
    dish_values = dict(name="Synthetic dish", veg_type="veg", jain_friendly=True, spice_level=0,
                       allergens=[], price=Decimal("50.25"), prep_minutes=10, rating=Decimal("4.0"))
    insert(db, m.Dish, id=dish, restaurant_id=restaurant, **dish_values)
    insert(db, m.Dish, id=other_dish, restaurant_id=other_restaurant, **dish_values)
    for address_id, user_id in ((address, user), (other_address, other_user)):
        insert(db, m.Address, id=address_id, user_id=user_id, city="Pune", lat=18.52, lng=73.85)
    insert(db, m.Cart, id=cart, user_id=user, restaurant_id=restaurant, version=2,
           budget_limit=Decimal("300.00"), budget_source="request", budget_strict=True,
           eta_limit_minutes=30, eta_source="request")
    return dict(user=user, other_user=other_user, address=address, other_address=other_address,
                cart=cart, restaurant=restaurant, other_restaurant=other_restaurant, dish=dish, other_dish=other_dish)


@pytest.fixture
def confirmation_values(sample):
    return dict(
        id=uuid4(), user_id=sample["user"], cart_id=sample["cart"], cart_version=2,
        address_id=sample["address"], items_snapshot=[{"dish_id": sample["dish"], "name": "Synthetic dish", "quantity": 1}],
        prices_snapshot={sample["dish"]: "50.25"}, address_snapshot={"city": "Pune", "lat": "18.52", "lng": "73.85"},
        limits_snapshot={"budget_limit": "300.00", "budget_source": "request", "budget_strict": True, "eta_limit_minutes": 30},
        total_amount=Decimal("50.25"), warning_codes=[],
    )


@pytest.fixture
def checkout(db, sample, confirmation_values):
    insert(db, m.OrderConfirmation, **confirmation_values)
    order = uuid4()
    insert(db, m.Order, id=order, user_id=sample["user"], confirmation_id=confirmation_values["id"],
           restaurant_id=sample["restaurant"], restaurant_name="Synthetic restaurant",
           address_snapshot=confirmation_values["address_snapshot"], total_amount=Decimal("50.25"))
    insert(db, m.OrderItem, order_id=order, dish_id=sample["dish"], dish_id_snapshot=sample["dish"],
           dish_name="Synthetic dish", unit_price=Decimal("50.25"), quantity=1)
    return order


def rejected(db, statement, constraint):
    with pytest.raises(IntegrityError) as error:
        with db.begin_nested():
            db.execute(statement)
    assert error.value.orig.diag.constraint_name == constraint


def test_deployed_tables_and_metadata_match(schema_engine):
    with schema_engine.connect() as connection:
        tables = set(inspect(connection).get_table_names(schema="public"))
        assert tables - {"alembic_version"} == EXPECTED_TABLES
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []


def test_eval_users_and_unknown_profile_allergens(db, sample):
    row = db.execute(select(m.User.__table__).where(m.User.id == sample["user"])).one()
    assert row.email is None and row.password_hash is None
    insert(db, m.UserProfile, user_id=sample["user"], diet="eggetarian", allergens=["sesame"], default_budget=100)
    assert db.scalar(select(m.UserProfile.allergens).where(m.UserProfile.user_id == sample["user"])) == ["sesame"]


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
def test_profile_diets_are_accepted(db, sample, diet):
    insert(db, m.UserProfile, user_id=sample["user"], diet=diet)


def test_invalid_profile_diet(db, sample):
    rejected(db, m.UserProfile.__table__.insert().values(user_id=sample["user"], diet="invalid"), "ck_profiles_diet")


def test_negative_profile_budget(db, sample):
    rejected(db, m.UserProfile.__table__.insert().values(user_id=sample["user"], diet="veg", default_budget=-1), "ck_profiles_budget")


@pytest.mark.parametrize("field,value,constraint", [("lat", 91, "ck_addresses_lat"), ("lng", -181, "ck_addresses_lng")])
def test_coordinate_ranges(db, sample, field, value, constraint):
    rejected(db, update(m.Address).where(m.Address.id == sample["address"]).values(**{field: value}), constraint)


@pytest.mark.parametrize("field,value,constraint", [
    ("veg_type", "fish", "ck_dishes_veg_type"), ("spice_level", -1, "ck_dishes_spice"),
    ("spice_level", 6, "ck_dishes_spice"), ("price", -1, "ck_dishes_price"),
    ("prep_minutes", 0, "ck_dishes_prep"), ("rating", 6, "ck_dishes_rating"),
])
def test_catalogue_ranges(db, sample, field, value, constraint):
    rejected(db, update(m.Dish).where(m.Dish.id == sample["dish"]).values(**{field: value}), constraint)


def test_one_cart_per_user(db, sample):
    rejected(db, m.Cart.__table__.insert().values(user_id=sample["user"]), "uq_carts_user")


@pytest.mark.parametrize("quantity", [0, -1])
def test_cart_quantities_are_positive(db, sample, quantity):
    rejected(db, m.CartItem.__table__.insert().values(cart_id=sample["cart"], dish_id=sample["dish"],
             restaurant_id=sample["restaurant"], quantity=quantity), "ck_cart_items_quantity")


def test_cart_items_cannot_mix_restaurants(db, sample):
    rejected(db, m.CartItem.__table__.insert().values(cart_id=sample["cart"], dish_id=sample["other_dish"],
             restaurant_id=sample["other_restaurant"], quantity=1), "fk_cart_items_cart_restaurant")
    rejected(db, m.CartItem.__table__.insert().values(cart_id=sample["cart"], dish_id=sample["other_dish"],
             restaurant_id=sample["restaurant"], quantity=1), "fk_cart_items_dish_restaurant")


@pytest.mark.parametrize("values,constraint", [
    ({"version": -1}, "ck_carts_version"), ({"budget_limit": -1}, "ck_carts_budget"),
    ({"budget_source": None}, "ck_carts_budget_policy"), ({"budget_strict": False}, "ck_carts_budget_policy"),
    ({"budget_source": "profile"}, "ck_carts_budget_policy"), ({"eta_limit_minutes": 0}, "ck_carts_eta"),
    ({"eta_source": None}, "ck_carts_eta_source"), ({"eta_source": "profile"}, "ck_carts_eta_source"),
    ({"eta_limit_minutes": None}, "ck_carts_eta_source"),
])
def test_cart_limits_are_consistent(db, sample, values, constraint):
    rejected(db, update(m.Cart).where(m.Cart.id == sample["cart"]).values(**values), constraint)


def test_empty_cart_keeps_limits(db, sample):
    insert(db, m.CartItem, cart_id=sample["cart"], dish_id=sample["dish"], restaurant_id=sample["restaurant"], quantity=1)
    # Delete only the item inserted above, inside this test's rollback transaction.
    db.execute(delete(m.CartItem).where(m.CartItem.cart_id == sample["cart"]))
    row = db.execute(select(m.Cart.__table__).where(m.Cart.id == sample["cart"])).one()
    assert (row.budget_limit, row.budget_source, row.budget_strict, row.eta_limit_minutes) == (Decimal("300.00"), "request", True, 30)


def test_confirmation_ownership_and_snapshots(db, sample, confirmation_values):
    wrong_cart = dict(confirmation_values, user_id=sample["other_user"], address_id=sample["other_address"])
    rejected(db, m.OrderConfirmation.__table__.insert().values(**wrong_cart), "fk_confirmations_owned_cart")
    wrong_address = dict(confirmation_values, address_id=sample["other_address"])
    rejected(db, m.OrderConfirmation.__table__.insert().values(**wrong_address), "fk_confirmations_owned_address")
    insert(db, m.OrderConfirmation, **confirmation_values)
    row = db.execute(select(m.OrderConfirmation.__table__).where(m.OrderConfirmation.id == confirmation_values["id"])).one()
    assert row.expires_at - row.created_at == timedelta(minutes=5)
    assert row.created_at.tzinfo is not None
    assert row.cart_version == 2 and row.prices_snapshot == confirmation_values["prices_snapshot"]


@pytest.mark.parametrize("field,value,constraint", [
    ("cart_version", -1, "ck_confirmations_version"), ("total_amount", -1, "ck_confirmations_total"),
    ("items_snapshot", {}, "ck_confirmations_items"), ("prices_snapshot", [], "ck_confirmations_prices"),
    ("address_snapshot", [], "ck_confirmations_address"), ("limits_snapshot", [], "ck_confirmations_limits"),
])
def test_confirmation_snapshot_constraints(db, confirmation_values, field, value, constraint):
    rejected(db, m.OrderConfirmation.__table__.insert().values(**dict(confirmation_values, **{field: value})), constraint)


def test_confirmation_times(db, confirmation_values):
    now = datetime.now(timezone.utc)
    rejected(db, m.OrderConfirmation.__table__.insert().values(**dict(confirmation_values, created_at=now, expires_at=now)), "ck_confirmations_expiry")
    rejected(db, m.OrderConfirmation.__table__.insert().values(**dict(confirmation_values, created_at=now,
             expires_at=now + timedelta(minutes=5), used_at=now + timedelta(minutes=6))), "ck_confirmations_used")


def test_confirmation_can_only_back_one_order(db, sample, checkout, confirmation_values):
    rejected(db, m.Order.__table__.insert().values(user_id=sample["user"], confirmation_id=confirmation_values["id"],
             restaurant_id=sample["restaurant"], restaurant_name="Synthetic", address_snapshot={}, total_amount=0), "uq_orders_confirmation")


def test_order_cannot_use_another_users_confirmation(db, sample, confirmation_values):
    insert(db, m.OrderConfirmation, **confirmation_values)
    rejected(db, m.Order.__table__.insert().values(user_id=sample["other_user"], confirmation_id=confirmation_values["id"],
             restaurant_id=sample["restaurant"], restaurant_name="Synthetic", address_snapshot={}, total_amount=0), "fk_orders_owned_confirmation")


@pytest.mark.parametrize("status", ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"])
def test_order_statuses_and_history(db, checkout, status):
    db.execute(update(m.Order).where(m.Order.id == checkout).values(status=status))
    insert(db, m.OrderStatusHistory, order_id=checkout, status=status)


def test_invalid_order_statuses(db, checkout):
    rejected(db, update(m.Order).where(m.Order.id == checkout).values(status="PAID"), "ck_orders_status")
    rejected(db, m.OrderStatusHistory.__table__.insert().values(order_id=checkout, status="PAID"), "ck_order_history_status")


@pytest.mark.parametrize("values,constraint", [({"quantity": 0}, "ck_order_items_quantity"), ({"unit_price": -1}, "ck_order_items_price")])
def test_order_item_constraints(db, checkout, values, constraint):
    rejected(db, update(m.OrderItem).where(m.OrderItem.order_id == checkout).values(**values), constraint)


def test_catalogue_edits_do_not_change_order_snapshots(db, sample, checkout):
    db.execute(update(m.Dish).where(m.Dish.id == sample["dish"]).values(name="Changed", price=999))
    db.execute(update(m.Restaurant).where(m.Restaurant.id == sample["restaurant"]).values(name="Changed"))
    db.execute(update(m.Address).where(m.Address.id == sample["address"]).values(city="Changed"))
    item = db.execute(select(m.OrderItem.__table__).where(m.OrderItem.order_id == checkout)).one()
    order = db.execute(select(m.Order.__table__).where(m.Order.id == checkout)).one()
    assert (item.dish_name, item.unit_price, item.dish_id_snapshot) == ("Synthetic dish", Decimal("50.25"), sample["dish"])
    assert order.restaurant_name == "Synthetic restaurant" and order.address_snapshot["city"] == "Pune"


def test_conversation_single_approval_slot(db, sample):
    conversation = uuid4()
    insert(db, m.Conversation, id=conversation, user_id=sample["user"], chat_allergies=["sesame"])
    statement = update(m.Conversation).where(m.Conversation.id == conversation)
    rejected(db, statement.values(pending_action="place_order"), "ck_conversations_pending_complete")
    pending = dict(pending_action="place_order", pending_payload={"synthetic": True}, pending_cart_version=2,
                   pending_expires_at=datetime.now(timezone.utc) + timedelta(minutes=5))
    db.execute(statement.values(**pending))
    db.execute(statement.values(pending_action="clear_cart"))
    assert db.scalar(select(func.count()).select_from(m.Conversation).where(m.Conversation.id == conversation)) == 1
    rejected(db, statement.values(pending_cart_version=-1), "ck_conversations_pending_version")
    rejected(db, statement.values(pending_payload=[]), "ck_conversations_pending_payload")
    rejected(db, statement.values(pending_used_at=pending["pending_expires_at"] + timedelta(seconds=1)), "ck_conversations_pending_used")
    insert(db, m.Message, conversation_id=conversation, role="user", content="Synthetic allergy request")
    rejected(db, m.Message.__table__.insert().values(conversation_id=conversation, role="invalid", content="Synthetic"), "ck_messages_role")


def test_foreign_keys_reject_unknown_users(db):
    with pytest.raises(IntegrityError):
        with db.begin_nested():
            insert(db, m.UserProfile, user_id=uuid4(), diet="veg")


def test_outer_transaction_leaves_no_rows(schema_engine):
    user = uuid4()
    with schema_engine.connect() as connection:
        transaction = connection.begin()
        insert(connection, m.User, id=user)
        transaction.rollback()
        assert connection.scalar(select(func.count()).select_from(m.User).where(m.User.id == user)) == 0
