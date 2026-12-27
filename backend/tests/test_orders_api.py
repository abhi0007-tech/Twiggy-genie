"""GET /api/orders, GET /api/orders/{id}, POST /api/orders/{id}/cancel and next_status_at.

Real HTTP against the app (chat_env), fresh eval users, everything rolled back. Orders
are placed through Review and Confirm (no model), then moved to a stage by backdating
created_at inside the test transaction.
"""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from uuid import uuid4

import pytest
from sqlalchemy import select

from backend.api import orders as orders_api
from backend.models import Order, OrderStatusHistory
from backend.services import conversations
from backend.tests.test_agent_graph import chat_env, eligible_dishes  # noqa: F401
from backend.tests.test_eval_mcp import bearer, eval_app  # noqa: F401


# Seconds after placement -> (status, seconds of the next stage or None).
STAGES = {5: ("PLACED", 15), 20: ("ACCEPTED", 35), 50: ("PREPARING", 90),
          100: ("OUT_FOR_DELIVERY", 150), 200: ("DELIVERED", None)}
DETAIL_FIELDS = {"id", "status", "restaurant_name", "items", "total", "address", "placed_at",
                 "estimated_delivery_at", "next_status_at", "status_history"}


@pytest.fixture
def orders_env(chat_env, monkeypatch):
    app, settings, session_scope, rest, new_user, _ = chat_env
    monkeypatch.setattr(orders_api, "get_session_factory", lambda: session_scope)
    dish = eligible_dishes(session_scope)[0]

    def place(token, quantity=1, dish=dish):
        """One order through the user's own buttons: REST cart, Review, Confirm."""
        with session_scope() as session:
            conversation = str(conversations.start_conversation(session, token, settings))
            session.commit()
        assert rest.post("/api/cart/items", headers=bearer(token),
                         json={"dish_id": dish, "quantity": quantity}).status_code == 200
        approval = rest.post(f"/api/chat/{conversation}/review", headers=bearer(token)).json()["events"][0]
        events = rest.post(f"/api/chat/{conversation}/approve", headers=bearer(token),
                           json={"acknowledge_warnings": approval["needs_acknowledgement"]}).json()["events"]
        return next(e for e in events if e["type"] == "order_placed")["order_id"]

    def age(order_id, seconds):
        """Make the order `seconds` old, before anything has advanced it."""
        placed_at = datetime.now(timezone.utc) - timedelta(seconds=seconds)
        with session_scope() as session:
            session.get(Order, order_id).created_at = placed_at
            for row in session.scalars(select(OrderStatusHistory).where(OrderStatusHistory.order_id == order_id)):
                row.created_at = placed_at  # Only the PLACED row exists yet.
            session.commit()
        return placed_at

    yield rest, new_user, place, age


def at(value):
    return datetime.fromisoformat(value)


@pytest.mark.neon
def test_list_is_newest_first_with_the_detail_fields_and_the_active_filter(orders_env):
    rest, new_user, place, age = orders_env
    token, _ = new_user()
    delivered, active = place(token), place(token, quantity=2)
    age(delivered, 300)
    age(active, 5)
    response = rest.get("/api/orders", headers=bearer(token))
    assert response.status_code == 200, response.text
    listed = response.json()
    assert [o["id"] for o in listed] == [active, delivered]
    assert all(set(o) == DETAIL_FIELDS for o in listed)
    assert [o["status"] for o in listed] == ["PLACED", "DELIVERED"]
    only_active = rest.get("/api/orders", headers=bearer(token), params={"active": "true"}).json()
    assert [o["id"] for o in only_active] == [active]
    assert rest.get("/api/orders", headers=bearer(new_user()[0])).json() == []
    assert rest.get("/api/orders").status_code == 401


@pytest.mark.neon
def test_detail_has_items_address_and_history_and_another_user_gets_404(orders_env):
    rest, new_user, place, age = orders_env
    token, _ = new_user()
    other, _ = new_user()
    order = place(token, quantity=2)
    age(order, 50)
    response = rest.get(f"/api/orders/{order}", headers=bearer(token))
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == DETAIL_FIELDS and body["id"] == order and body["status"] == "PREPARING"
    [line] = body["items"]
    assert line["quantity"] == 2 and Decimal(line["line_total"]) == Decimal(body["total"])
    assert set(line) == {"dish_id", "name", "quantity", "line_total"}
    assert body["address"] == {"label": "Default", "address_line": None, "city": "Bengaluru"}
    assert [h["status"] for h in body["status_history"]] == ["PLACED", "ACCEPTED", "PREPARING"]
    assert at(body["estimated_delivery_at"]) == at(body["placed_at"]) + timedelta(seconds=150)
    for path in (f"/api/orders/{order}", f"/api/orders/{order}/cancel"):
        method = rest.get if path.endswith(order) else (lambda p, **kw: rest.post(p, json={"confirm": True}, **kw))
        response = method(path, headers=bearer(other))
        assert response.status_code == 404 and response.json()["detail"]["code"] == "ORDER_NOT_FOUND"
    assert rest.get(f"/api/orders/{uuid4()}", headers=bearer(token)).status_code == 404


@pytest.mark.neon
def test_order_lines_carry_the_ordered_dish_id_in_list_detail_and_cancel(orders_env, chat_env):
    rest, new_user, place, age = orders_env
    session_scope = chat_env[2]
    first, second = eligible_dishes(session_scope)[:2]
    token, _ = new_user()
    other, _ = new_user()
    one, two = place(token, dish=first), place(token, quantity=3, dish=second)
    age(one, 300)
    age(two, 5)
    listed = {o["id"]: o for o in rest.get("/api/orders", headers=bearer(token)).json()}
    assert [(l["dish_id"], l["quantity"]) for l in listed[one]["items"]] == [(first, 1)]
    assert [(l["dish_id"], l["quantity"]) for l in listed[two]["items"]] == [(second, 3)]
    detail = rest.get(f"/api/orders/{two}", headers=bearer(token)).json()
    assert [l["dish_id"] for l in detail["items"]] == [second]
    cancelled = rest.post(f"/api/orders/{two}/cancel", headers=bearer(token), json={"confirm": True}).json()
    assert cancelled["status"] == "CANCELLED" and [l["dish_id"] for l in cancelled["items"]] == [second]
    assert rest.get("/api/orders", headers=bearer(other)).json() == []
    assert rest.get(f"/api/orders/{two}", headers=bearer(other)).status_code == 404


@pytest.mark.neon
@pytest.mark.parametrize("seconds", sorted(STAGES))
def test_next_status_at_at_each_stage(orders_env, seconds):
    rest, new_user, place, age = orders_env
    token, _ = new_user()
    order = place(token)
    placed_at = age(order, seconds)
    body = rest.get(f"/api/orders/{order}", headers=bearer(token)).json()
    status, offset = STAGES[seconds]
    assert body["status"] == status
    if offset is None:
        assert body["next_status_at"] is None
    else:
        assert at(body["next_status_at"]) == placed_at + timedelta(seconds=offset)


@pytest.mark.neon
def test_cancel_at_placed_works_and_a_second_cancel_changes_nothing(orders_env):
    rest, new_user, place, age = orders_env
    token, _ = new_user()
    order = place(token)
    age(order, 5)
    response = rest.post(f"/api/orders/{order}/cancel", headers=bearer(token), json={"confirm": True})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "CANCELLED" and body["next_status_at"] is None
    assert [h["status"] for h in body["status_history"]] == ["PLACED", "CANCELLED"]
    # The existing service rule: cancelling a cancelled order returns it unchanged.
    again = rest.post(f"/api/orders/{order}/cancel", headers=bearer(token), json={"confirm": True})
    assert again.status_code == 200 and again.json() == body


@pytest.mark.neon
def test_cancel_at_preparing_is_allowed(orders_env):
    rest, new_user, place, age = orders_env
    token, _ = new_user()
    order = place(token)
    age(order, 50)
    response = rest.post(f"/api/orders/{order}/cancel", headers=bearer(token), json={"confirm": True})
    assert response.status_code == 200, response.text
    assert [h["status"] for h in response.json()["status_history"]] == ["PLACED", "ACCEPTED", "PREPARING", "CANCELLED"]


@pytest.mark.neon
def test_cancel_after_preparing_is_rejected_with_the_existing_code(orders_env):
    rest, new_user, place, age = orders_env
    token, _ = new_user()
    order = place(token)
    age(order, 100)
    response = rest.post(f"/api/orders/{order}/cancel", headers=bearer(token), json={"confirm": True})
    assert response.status_code == 409 and response.json()["detail"] == {
        "code": "ORDER_NOT_CANCELLABLE", "message": "Only PLACED, ACCEPTED or PREPARING orders can be cancelled."}
    assert rest.get(f"/api/orders/{order}", headers=bearer(token)).json()["status"] == "OUT_FOR_DELIVERY"


@pytest.mark.neon
def test_cancel_needs_exactly_confirm_true(orders_env):
    rest, new_user, place, age = orders_env
    token, _ = new_user()
    order = place(token)
    age(order, 5)
    path = f"/api/orders/{order}/cancel"
    for body in (None, {}, {"confirm": False}, {"confirm": "true"}, {"confirm": True, "reason": "x"},
                 {"confirm": True, "status": "CANCELLED"}):
        response = rest.post(path, headers=bearer(token), **({} if body is None else {"json": body}))
        assert response.status_code == 422, body
    assert rest.post(path, json={"confirm": True}).status_code == 401
    assert rest.get(f"/api/orders/{order}", headers=bearer(token)).json()["status"] == "PLACED"


@pytest.mark.neon
def test_the_event_stream_carries_next_status_at(orders_env):
    rest, new_user, place, age = orders_env
    token, _ = new_user()

    def events(order, wanted):
        found = []
        with rest.stream("GET", f"/api/orders/{order}/events", headers=bearer(token)) as response:
            assert response.status_code == 200
            for line in response.iter_lines():
                if line.startswith("data: "):
                    found.append(json.loads(line[6:]))
                    if len(found) == wanted:
                        break
        return found

    preparing = place(token)
    placed_at = age(preparing, 50)
    found = events(preparing, 3)
    assert [e["status"] for e in found] == ["PLACED", "ACCEPTED", "PREPARING"]
    # Each event: when the stage after it is due; the newest one matches the order's next_status_at.
    assert [at(e["next_status_at"]) for e in found] == [placed_at + timedelta(seconds=s) for s in (15, 35, 90)]
    detail = rest.get(f"/api/orders/{preparing}", headers=bearer(token)).json()
    assert at(found[-1]["next_status_at"]) == at(detail["next_status_at"])

    delivered = place(token)
    age(delivered, 200)
    found = events(delivered, 5)
    assert [e["status"] for e in found][-1] == "DELIVERED" and found[-1]["next_status_at"] is None
    assert [at(e["next_status_at"]) - at(found[0]["created_at"]) for e in found[:-1]] == [
        timedelta(seconds=s) for s in (15, 35, 90, 150)]


@pytest.mark.neon
def test_the_list_never_returns_another_users_orders(orders_env):
    rest, new_user, place, age = orders_env
    alice, _ = new_user()
    bob, _ = new_user()
    alices, bobs = place(alice), place(bob)
    assert [o["id"] for o in rest.get("/api/orders", headers=bearer(alice)).json()] == [alices]
    assert [o["id"] for o in rest.get("/api/orders", headers=bearer(bob)).json()] == [bobs]
    assert [o["id"] for o in rest.get("/api/orders", headers=bearer(bob), params={"active": "true"}).json()] == [bobs]


@pytest.mark.neon
def test_the_list_is_capped_at_20_newest_first(orders_env, chat_env):
    """21 orders, inserted directly with a real confirmation each (placing 21 through the UI would be slow)."""
    from backend.models import Dish, Restaurant
    from backend.services import checkout

    rest, new_user, place, _ = orders_env
    _, settings, session_scope, *_ = chat_env
    token, user_id = new_user()
    newest = place(token)  # One real order, newest of all.
    dish = eligible_dishes(session_scope)[0]
    assert rest.post("/api/cart/items", headers=bearer(token), json={"dish_id": dish, "quantity": 1}).status_code == 200
    now = datetime.now(timezone.utc)
    with session_scope() as session:
        restaurant = session.scalar(select(Restaurant).join(Dish, Dish.restaurant_id == Restaurant.id)
                                    .where(Dish.id == dish))
        for index in range(20):
            preview = checkout.preview_order(session, token, settings, {})
            session.add(Order(user_id=user_id, confirmation_id=preview.confirmation_id, restaurant_id=restaurant.id,
                              restaurant_name=restaurant.name, address_snapshot={"city": "Bengaluru"},
                              total_amount=preview.total, created_at=now - timedelta(days=1, minutes=index)))
        session.commit()
    listed = rest.get("/api/orders", headers=bearer(token)).json()
    assert len(listed) == 20 and listed[0]["id"] == newest
    placed = [at(o["placed_at"]) for o in listed]
    assert placed == sorted(placed, reverse=True)
    assert orders_api.LIST_LIMIT == 20


@pytest.mark.neon
def test_cancel_works_from_accepted(orders_env):
    rest, new_user, place, age = orders_env
    token, _ = new_user()
    order = place(token)
    age(order, 20)
    response = rest.post(f"/api/orders/{order}/cancel", headers=bearer(token), json={"confirm": True})
    assert response.status_code == 200, response.text
    assert [h["status"] for h in response.json()["status_history"]] == ["PLACED", "ACCEPTED", "CANCELLED"]


@pytest.mark.neon
@pytest.mark.parametrize(("seconds", "status"), [(100, "OUT_FOR_DELIVERY"), (200, "DELIVERED")])
def test_cancel_is_409_from_out_for_delivery_and_delivered(orders_env, seconds, status):
    rest, new_user, place, age = orders_env
    token, _ = new_user()
    order = place(token)
    age(order, seconds)
    response = rest.post(f"/api/orders/{order}/cancel", headers=bearer(token), json={"confirm": True})
    assert response.status_code == 409 and response.json()["detail"]["code"] == "ORDER_NOT_CANCELLABLE"
    assert rest.get(f"/api/orders/{order}", headers=bearer(token)).json()["status"] == status


@pytest.mark.neon
def test_a_non_uuid_order_id_is_422(orders_env):
    rest, new_user, _, _ = orders_env
    token, _ = new_user()
    assert rest.get("/api/orders/not-a-uuid", headers=bearer(token)).status_code == 422
    assert rest.post("/api/orders/not-a-uuid/cancel", headers=bearer(token), json={"confirm": True}).status_code == 422
    assert rest.get("/api/orders/not-a-uuid/events", headers=bearer(token)).status_code == 422


def test_the_cancel_route_adds_no_tool_and_the_model_cannot_cancel():
    """Offline. The REST cancel route is not a tool. MCP keeps its one existing cancel_order tool
    (button-approved, one of the fixed tool names); the model's tool list never includes it."""
    import asyncio

    from backend.agent.tools import MODEL_TOOL_NAMES, NEVER_FOR_MODEL
    from backend.config import Settings
    from backend.mcp_server.server import create_mcp_server
    from backend.tests.test_eval_mcp import EXPECTED_MCP_TOOLS

    names = {tool.name for tool in asyncio.run(create_mcp_server(Settings(_env_file=None)).list_tools())}
    assert names == EXPECTED_MCP_TOOLS and [n for n in names if "cancel" in n] == ["cancel_order"]
    assert "cancel_order" in NEVER_FOR_MODEL and not [n for n in MODEL_TOOL_NAMES if "cancel" in n]
