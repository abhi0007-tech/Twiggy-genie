from copy import deepcopy
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from fastapi import HTTPException
import pytest
from sqlalchemy import func, select

from backend.models import Address, Order, OrderConfirmation
from backend.schemas.checkout import PreviewOrderRequest
from backend.services import checkout
from backend.services.cart import CartError, command
from backend.tests.test_cart import cart_context, saved_state  # noqa: F401
from backend.tests.test_neon_constraints import db, schema_engine  # noqa: F401


@pytest.mark.parametrize("payload", [
    {"address_id": "a free-text address"}, {"address": "some street"},
    {"address_line": "some street"}, {"city": "Pune"}, {"lat": 0, "lng": 0},
    {"user_id": str(uuid4())}, {"allergens": []}, {"conversation_id": str(uuid4())},
])
def test_preview_accepts_only_an_optional_saved_address_uuid(payload):
    with pytest.raises(CartError) as error:
        command(PreviewOrderRequest, payload)
    assert error.value.code == "INVALID_ARGUMENTS"


def preview(context, payload=None, index=0):
    session, services, *_ = context
    service = services[index]
    return checkout.preview_order(session, service._token, service.settings, payload,
                                  conversation_id=service.conversation_id)


def validate(context, identifier, index=0):
    session, services, *_ = context
    return checkout.validate_confirmation(session, services[index]._token, services[index].settings, identifier)


def confirmations(context):
    session, _, _, users, *_ = context
    return list(session.execute(select(OrderConfirmation.__table__).where(
        OrderConfirmation.user_id.in_([user.id for user in users]),
    ).order_by(OrderConfirmation.id)))


def reject_unchanged(context, code, call):
    before = saved_state(context), confirmations(context)
    with pytest.raises(CartError) as error:
        call()
    assert error.value.code == code
    assert (saved_state(context), confirmations(context)) == before


@pytest.mark.neon
class TestPreview:
    def test_preview_stores_owned_immutable_snapshots_without_changing_cart_or_ordering(self, cart_context):
        session, services, prefix, users, _, addresses, _, _, dishes = cart_context
        cart = services[0].add_item({"dish_id": prefix + "1", "quantity": 2,
                                     "budget_limit": 300, "eta_limit_minutes": 30})
        before = saved_state(cart_context)
        result = preview(cart_context)
        row = validate(cart_context, result.confirmation_id)
        assert row.id.version == 4 and row.user_id == users[0].id and row.cart_id == cart.id
        assert row.cart_version == cart.version and row.used_at is None
        assert row.expires_at == result.expires_at == row.created_at + timedelta(minutes=5)
        assert row.created_at.tzinfo is not None
        assert row.items_snapshot == [item.model_dump(mode="json") for item in result.items]
        assert Decimal(row.prices_snapshot[prefix + "1"]) == 100
        assert row.total_amount == result.total == 200 and result.delivery_minutes == 10
        assert row.address_id == addresses[0].id and row.address_snapshot["id"] == str(addresses[0].id)
        assert row.address_snapshot["city"] == "Pune"
        assert row.limits_snapshot == {"budget_limit": "300.00", "budget_source": "request",
            "budget_strict": True, "eta_limit_minutes": 30, "eta_source": "request", "profile_default_budget": "500.00"}
        assert row.warning_codes == result.warning_codes == []
        assert saved_state(cart_context) == before
        assert session.scalar(select(func.count()).select_from(Order).where(Order.user_id == users[0].id)) == 0
        snapshots = deepcopy((row.items_snapshot, row.prices_snapshot, row.address_snapshot, row.limits_snapshot))
        dishes[0].name, dishes[0].price = "Changed synthetic name", Decimal("125")
        addresses[0].label = "Changed synthetic label"
        session.commit()
        session.refresh(row)
        assert (row.items_snapshot, row.prices_snapshot, row.address_snapshot, row.limits_snapshot) == snapshots
        assert "description" not in result.model_dump_json().casefold()

    @pytest.mark.parametrize("quantity,profile_budget,hard_budget,allergens,codes", [
        (6, 500, None, [], ["OVER_DEFAULT_BUDGET"]),
        (6, 500, 700, [], ["OVER_DEFAULT_BUDGET"]),
        (21, 3000, 3000, [], ["HIGH_VALUE"]),
        (1, 500, None, ["sesame"], ["ALLERGEN_UNVERIFIED"]),
        (21, 500, 3000, ["sesame"], ["ALLERGEN_UNVERIFIED", "HIGH_VALUE", "OVER_DEFAULT_BUDGET"]),
        (5, 500, None, [], []),
        (20, 3000, 3000, [], []),
    ])
    def test_warning_codes_and_exact_thresholds(self, cart_context, quantity, profile_budget, hard_budget, allergens, codes):
        session, services, prefix, _, profiles, *_ = cart_context
        profiles[0].default_budget, profiles[0].allergens = profile_budget, allergens
        session.commit()
        services[0].add_item({"dish_id": prefix + "1", "quantity": quantity, "budget_limit": hard_budget})
        result = preview(cart_context)
        assert result.warning_codes == validate(cart_context, result.confirmation_id).warning_codes == codes
        assert result.items[0].safety.status == ("unverified" if allergens else "eligible")

    @pytest.mark.parametrize("removed", [False, True])
    def test_empty_cart_is_rejected_without_a_confirmation(self, cart_context, removed):
        _, services, prefix, *_ = cart_context
        if removed:
            services[0].add_item({"dish_id": prefix + "1", "quantity": 1, "budget_limit": 300})
            services[0].remove_item({"dish_id": prefix + "1"})
        reject_unchanged(cart_context, "EMPTY_CART", lambda: preview(cart_context))

    def test_default_and_selected_saved_addresses_are_owned_and_in_cart_city(self, cart_context):
        session, services, prefix, users, _, addresses, *_ = cart_context
        services[0].add_item({"dish_id": prefix + "1", "quantity": 1, "eta_limit_minutes": 30})
        chosen = Address(user_id=users[0].id, city="Pune", lat=0, lng=Decimal("0.01"), label="Chosen")
        wrong_city = Address(user_id=users[0].id, city="Delhi", lat=0, lng=0)
        far = Address(user_id=users[0].id, city="Pune", lat=0, lng=1)
        session.add_all([chosen, wrong_city, far])
        session.commit()
        default = preview(cart_context)
        assert validate(cart_context, default.confirmation_id).address_id == addresses[0].id
        selected = preview(cart_context, {"address_id": str(chosen.id)})
        assert validate(cart_context, selected.confirmation_id).address_id == chosen.id
        assert selected.delivery_minutes > default.delivery_minutes
        for identifier, code in ((addresses[1].id, "ADDRESS_NOT_FOUND"), (uuid4(), "ADDRESS_NOT_FOUND"),
                                 (wrong_city.id, "CITY_MISMATCH"), (far.id, "ETA_EXCEEDED")):
            reject_unchanged(cart_context, code, lambda: preview(cart_context, {"address_id": identifier}))
        assert validate(cart_context, selected.confirmation_id).id == selected.confirmation_id

    @pytest.mark.parametrize("change,code", [
        ("closed", "RESTAURANT_CLOSED"), ("city", "CITY_MISMATCH"), ("diet", "DIET_VIOLATION"),
        ("allergy", "ALLERGEN_VIOLATION"), ("chat_allergy", "ALLERGEN_VIOLATION"),
        ("price", "BUDGET_EXCEEDED"), ("prep", "ETA_EXCEEDED"),
    ])
    def test_preview_rechecks_current_rules_for_the_whole_cart(self, cart_context, change, code):
        session, services, prefix, _, profiles, _, conversations, restaurants, dishes = cart_context
        services[0].add_item({"dish_id": prefix + "1", "quantity": 1, "budget_limit": 500, "eta_limit_minutes": 30})
        services[0].add_item({"dish_id": prefix + "3", "quantity": 1})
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
        elif change == "price":
            dishes[2].price = 450
        else:
            dishes[2].prep_minutes = 31
        session.commit()
        reject_unchanged(cart_context, code, lambda: preview(cart_context))

    def test_five_minute_expiry_is_enforced_at_the_boundary(self, cart_context, monkeypatch):
        _, services, prefix, *_ = cart_context
        clock = [datetime(2026, 12, 22, tzinfo=timezone.utc)]
        monkeypatch.setattr(checkout, "utc_now", lambda: clock[0])
        services[0].add_item({"dish_id": prefix + "1", "quantity": 1})
        result = preview(cart_context)
        assert result.expires_at == clock[0] + timedelta(minutes=5)
        clock[0] = result.expires_at - timedelta(microseconds=1)
        assert validate(cart_context, result.confirmation_id).used_at is None
        clock[0] = result.expires_at
        reject_unchanged(cart_context, "CONFIRMATION_EXPIRED", lambda: validate(cart_context, result.confirmation_id))

    def test_new_preview_supersedes_old_even_under_a_frozen_clock_without_affecting_another_user(self, cart_context, monkeypatch):
        _, services, prefix, *_ = cart_context
        monkeypatch.setattr(checkout, "utc_now", lambda: datetime(2026, 12, 22, tzinfo=timezone.utc))
        for service in services:
            service.add_item({"dish_id": prefix + "1", "quantity": 1})
        first, other = preview(cart_context), preview(cart_context, index=1)
        old_snapshots = confirmations(cart_context)
        second = preview(cart_context)
        assert first.confirmation_id != second.confirmation_id
        reject_unchanged(cart_context, "CONFIRMATION_SUPERSEDED", lambda: validate(cart_context, first.confirmation_id))
        assert validate(cart_context, second.confirmation_id).id == second.confirmation_id
        assert validate(cart_context, other.confirmation_id, index=1).id == other.confirmation_id
        assert all(row in confirmations(cart_context) for row in old_snapshots)

    @pytest.mark.parametrize("change", ["add", "update", "remove", "replace", "constraints", "clear"])
    def test_every_actual_cart_change_invalidates_the_preview(self, cart_context, change):
        _, services, prefix, *_ = cart_context
        cart = services[0]
        cart.add_item({"dish_id": prefix + "1", "quantity": 2, "budget_limit": 300, "eta_limit_minutes": 30})
        result = preview(cart_context)
        changes = {
            "add": lambda: cart.add_item({"dish_id": prefix + "1", "quantity": 1}),
            "update": lambda: cart.update_item({"dish_id": prefix + "1", "quantity": 1}),
            "remove": lambda: cart.remove_item({"dish_id": prefix + "1"}),
            "replace": lambda: cart.replace_item({"dish_id": prefix + "1", "replacement_dish_id": prefix + "2", "quantity": 1}),
            "constraints": lambda: cart.update_constraints({"budget_limit": 250}),
            "clear": cart.clear_cart,  # Application service, never the MCP placeholder.
        }
        changes[change]()
        reject_unchanged(cart_context, "CONFIRMATION_STALE", lambda: validate(cart_context, result.confirmation_id))

    def test_noop_and_failed_cart_changes_leave_the_preview_valid(self, cart_context):
        _, services, prefix, *_ = cart_context
        cart = services[0]
        cart.add_item({"dish_id": prefix + "1", "quantity": 2, "budget_limit": 300})
        result = preview(cart_context)
        cart.update_item({"dish_id": prefix + "1", "quantity": 2})
        reject_unchanged(cart_context, "BUDGET_EXCEEDED", lambda: cart.add_item({"dish_id": prefix + "1", "quantity": 2}))
        assert validate(cart_context, result.confirmation_id).id == result.confirmation_id

    def test_failed_preview_write_rolls_back_and_does_not_supersede_previous_preview(self, cart_context, monkeypatch):
        session, services, prefix, *_ = cart_context
        services[0].add_item({"dish_id": prefix + "1", "quantity": 1})
        first = preview(cart_context)
        before = saved_state(cart_context), confirmations(cart_context)
        flush = session.flush
        def fail(*args, **kwargs):
            writing = any(isinstance(row, OrderConfirmation) for row in session.new)
            flush(*args, **kwargs)
            if writing:
                raise RuntimeError("Synthetic preview write failure")
        with monkeypatch.context() as patch:
            patch.setattr(session, "flush", fail)
            with pytest.raises(RuntimeError, match="Synthetic preview write failure"):
                preview(cart_context)
        assert (saved_state(cart_context), confirmations(cart_context)) == before
        assert validate(cart_context, first.confirmation_id).id == first.confirmation_id

    def test_confirmations_cannot_be_read_across_users_or_reused(self, cart_context):
        session, services, prefix, *_ = cart_context
        services[0].add_item({"dish_id": prefix + "1", "quantity": 1})
        result = preview(cart_context)
        reject_unchanged(cart_context, "CONFIRMATION_NOT_FOUND", lambda: validate(cart_context, result.confirmation_id, index=1))
        reject_unchanged(cart_context, "CONFIRMATION_NOT_FOUND", lambda: validate(cart_context, uuid4()))
        reject_unchanged(cart_context, "INVALID_ARGUMENTS", lambda: validate(cart_context, "not-a-uuid"))
        row = validate(cart_context, result.confirmation_id)
        row.used_at = row.created_at + timedelta(seconds=1)
        session.commit()
        reject_unchanged(cart_context, "CONFIRMATION_USED", lambda: validate(cart_context, result.confirmation_id))

    def test_missing_token_cannot_create_or_validate_a_confirmation(self, cart_context):
        session, services, *_ = cart_context
        before = saved_state(cart_context), confirmations(cart_context)
        for call in (lambda: checkout.preview_order(session, "", services[0].settings),
                     lambda: checkout.validate_confirmation(session, "", services[0].settings, uuid4())):
            with pytest.raises(HTTPException) as error:
                call()
            assert error.value.status_code == 401
        assert (saved_state(cart_context), confirmations(cart_context)) == before
