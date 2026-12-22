from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models import Order, OrderStatusHistory
from backend.schemas.orders import OrderRequest
from backend.services.orders import OrderError, OrderService
from backend.simulator.orders import TIMELINE, due_transitions, estimated_delivery_at
from backend.tests.test_cart import cart_context  # noqa: F401
from backend.tests.test_neon_constraints import db, schema_engine  # noqa: F401
from backend.tests.test_place_order import place, prepare
from backend.tests.test_preview import preview


@pytest.mark.parametrize("seconds,count", [(-1, 0), (0, 1), (14.999, 1), (15, 2),
    (34.999, 2), (35, 3), (89.999, 3), (90, 4), (149.999, 4), (150, 5), (100000, 5)])
def test_exact_timeline_boundaries_without_waiting(seconds, count):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    result = due_transitions(start, start + timedelta(seconds=seconds))
    assert result == [(status, start + timedelta(seconds=offset)) for offset, status in TIMELINE[:count]]
    assert estimated_delivery_at(start) == start + timedelta(seconds=150)


@pytest.mark.parametrize("naive_start", [True, False])
def test_timeline_rejects_naive_clocks(naive_start):
    aware = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="timezone-aware"):
        due_transitions(aware.replace(tzinfo=None) if naive_start else aware,
                        aware if naive_start else aware.replace(tzinfo=None))


@pytest.mark.parametrize("payload", [{}, {"order_id": "invalid"}, {"order_id": None},
    *({"order_id": str(uuid4()), key: "untrusted"} for key in ("user_id", "approved", "status", "clock"))])
def test_order_inputs_accept_only_an_order_uuid(payload):
    with pytest.raises(ValidationError):
        OrderRequest.model_validate(payload)


def make_order(context, index=0):
    if index == 0:
        confirmation = prepare(context)
    else:
        _, services, prefix, *_ = context
        services[index].add_item({"dish_id": prefix + "1", "quantity": 1})
        confirmation = preview(context, index=index)
    result = place(context, confirmation.confirmation_id, confirmation.warning_codes, index=index)
    context[0].commit()
    return result


def service(context, clock, index=0, session=None):
    original, carts, *_ = context
    return OrderService(session or original, carts[index]._token, carts[index].settings, clock=clock)


def database_state(session, identifier):
    session.flush()
    return (session.execute(select(Order.__table__).where(Order.id == identifier)).all(),
            session.execute(select(OrderStatusHistory.__table__).where(
                OrderStatusHistory.order_id == identifier).order_by(OrderStatusHistory.id)).all())


@pytest.mark.neon
class TestOrderService:
    def test_all_transitions_once_at_scheduled_times_and_no_clock_regression(self, cart_context, monkeypatch):
        session = cart_context[0]
        placed = make_order(cart_context)
        start = session.get(Order, placed.order_id).created_at
        clock = SimpleNamespace(now=start)
        orders = service(cart_context, lambda: clock.now)
        for seconds, status in TIMELINE:
            clock.now = start + timedelta(seconds=seconds)
            request = {"order_id": placed.order_id}
            with monkeypatch.context() as patch:
                patch.setattr(session, "commit", lambda: pytest.fail("Service committed the caller's transaction."))
                result = orders.track_order(request)
                assert orders.track_order(request) == result
            expected = due_transitions(start, clock.now)
            assert result.status == status
            assert [(row.status, row.created_at) for row in result.history] == expected
            assert result.estimated_delivery_at == start + timedelta(seconds=150)
        session.commit()
        clock.now = start
        assert orders.track_order(request) == result

    def test_restart_and_large_jump_backfill_all_steps_without_duplicate_history(self, cart_context):
        session = cart_context[0]
        placed = make_order(cart_context)
        start = session.get(Order, placed.order_id).created_at
        with Session(bind=session.bind, join_transaction_mode="create_savepoint", expire_on_commit=False) as restarted:
            result = service(cart_context, lambda: start + timedelta(days=2), session=restarted).track_order(
                {"order_id": placed.order_id})
            assert result.status == "DELIVERED" and len(result.history) == 5
            restarted.commit()
        with Session(bind=session.bind, join_transaction_mode="create_savepoint", expire_on_commit=False) as restarted:
            again = service(cart_context, lambda: start + timedelta(days=3), session=restarted).track_order(
                {"order_id": placed.order_id})
            assert again == result
            assert [(entry.status, entry.created_at) for entry in again.history] == due_transitions(start, start + timedelta(seconds=150))
            restarted.commit()

    @pytest.mark.parametrize("seconds,allowed", [(0, True), (15, True), (34.999, True),
                                                 (35, False), (90, False), (150, False)])
    def test_cancel_in_every_state_and_idempotence(self, cart_context, seconds, allowed):
        session = cart_context[0]
        placed = make_order(cart_context)
        start = session.get(Order, placed.order_id).created_at
        clock = SimpleNamespace(now=start + timedelta(seconds=seconds))
        orders = service(cart_context, lambda: clock.now)
        request = {"order_id": placed.order_id}
        before = database_state(session, placed.order_id)
        if not allowed:
            with pytest.raises(OrderError) as error:
                orders.cancel_order(request)
            assert error.value.code == "ORDER_NOT_CANCELLABLE"
            assert database_state(session, placed.order_id) == before
            return
        result = orders.cancel_order(request)
        assert result.status == "CANCELLED"
        assert [entry.status for entry in result.history] == [s for s, _ in due_transitions(start, clock.now)] + ["CANCELLED"]
        assert result.history[-1].created_at == clock.now
        session.commit()
        before = database_state(session, placed.order_id)
        clock.now = start + timedelta(days=1)
        assert orders.cancel_order(request) == orders.track_order(request) == result
        assert database_state(session, placed.order_id) == before

    def test_ownership_unknown_ids_and_newest_first_list(self, cart_context):
        session, carts, *_ = cart_context
        assert service(cart_context, lambda: datetime.now(timezone.utc)).list_orders().orders == []
        first = make_order(cart_context)
        second = make_order(cart_context, index=1)
        third = make_order(cart_context)
        start = max(session.get(Order, row.order_id).created_at for row in (first, second, third))
        orders = service(cart_context, lambda: start + timedelta(seconds=90))
        other = service(cart_context, lambda: start + timedelta(seconds=90), index=1)
        untouched = database_state(session, second.order_id)
        for method in (orders.track_order, orders.cancel_order):
            for invalid in ({}, {"order_id": "invalid"}, {"order_id": first.order_id, "user_id": uuid4()}):
                with pytest.raises(OrderError) as error:
                    method(invalid)
                assert error.value.code == "INVALID_ARGUMENTS"
            for identifier in (second.order_id, uuid4()):
                with pytest.raises(OrderError) as error:
                    method({"order_id": identifier})
                assert error.value.code == "ORDER_NOT_FOUND" and error.value.status_code == 404
        assert database_state(session, second.order_id) == untouched
        listed = orders.list_orders()
        assert [row.order_id for row in listed.orders] == [third.order_id, first.order_id]
        assert all(row.status == "OUT_FOR_DELIVERY" for row in listed.orders)
        assert database_state(session, second.order_id) == untouched
        assert [row.order_id for row in other.list_orders().orders] == [second.order_id]
        with pytest.raises(HTTPException) as error:
            OrderService(session, "synthetic-invalid-token", carts[0].settings)
        assert error.value.status_code == 401

    def test_failed_advance_or_cancel_rolls_back_history_and_status(self, cart_context, monkeypatch):
        session = cart_context[0]
        placed = make_order(cart_context)
        start = session.get(Order, placed.order_id).created_at
        request = {"order_id": placed.order_id}
        for operation, seconds in (("track_order", 150), ("cancel_order", 15)):
            orders = service(cart_context, lambda: start + timedelta(seconds=seconds))
            before = database_state(session, placed.order_id)
            with monkeypatch.context() as patch:
                def fail(_):
                    raise RuntimeError("Synthetic failure after history writes.")
                patch.setattr(orders, "_read", fail)
                with pytest.raises(RuntimeError):
                    getattr(orders, operation)(request)
            assert database_state(session, placed.order_id) == before
        assert service(cart_context, lambda: start + timedelta(seconds=150)).track_order(request).status == "DELIVERED"
