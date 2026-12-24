"""POST /api/chat/{id}/review (the Review order button). No model may be called.

Real HTTP against the app (chat_env): fresh eval users, the REST cart, everything
rolled back. Any model call fails the test.
"""
from decimal import Decimal
import math
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from backend.models import Conversation, Dish, Order, OrderConfirmation, Restaurant
from backend.services import conversations
from backend.services.cart import CartService
from backend.tests.test_agent_graph import chat_env, eligible_dishes  # noqa: F401
from backend.tests.test_eval_mcp import bearer, eval_app  # noqa: F401


REVIEW_READY = "Here is your order to review. Press Confirm to place it, or Decline to leave it."


@pytest.fixture
def review_env(chat_env):
    """chat_env with a model factory that fails the test if anything builds a model."""
    app, settings, session_scope, rest, new_user, _ = chat_env
    built = []

    def never(callbacks=None):
        built.append(1)
        pytest.fail("Review must never call the model.")
    app.state.chat_model_factory = never

    def conversation_for(token):
        with session_scope() as session:
            conversation = conversations.start_conversation(session, token, settings)
            session.commit()
            return str(conversation)

    def add(token, dish, quantity=1):
        response = rest.post("/api/cart/items", headers=bearer(token), json={"dish_id": dish, "quantity": quantity})
        assert response.status_code == 200, response.text

    def review(token, conversation, body=None):
        return rest.post(f"/api/chat/{conversation}/review", headers=bearer(token),
                         **({"json": body} if body is not None else {}))

    try:
        yield settings, session_scope, rest, new_user, conversation_for, add, review
    finally:
        assert built == []
        del app.state.chat_model_factory


def dish_price(session_scope, dish):
    with session_scope() as session:
        return session.scalar(select(Dish.price).where(Dish.id == dish))


def orders(session_scope, user_id):
    with session_scope() as session:
        return session.scalar(select(func.count()).select_from(Order).where(Order.user_id == user_id))


def pending(session_scope, conversation):
    with session_scope() as session:
        row = session.get(Conversation, conversation, populate_existing=True)
        return row.pending_action, row.pending_payload


@pytest.mark.neon
def test_review_creates_the_pending_approval_with_the_new_fields_and_no_confirmation_id(review_env):
    settings, session_scope, rest, new_user, conversation_for, add, review = review_env
    token, user_id = new_user()
    dish = eligible_dishes(session_scope)[0]
    conversation = conversation_for(token)
    add(token, dish, 2)
    response = review(token, conversation)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["conversation_id"] == conversation and body["reply"] == REVIEW_READY
    [event] = body["events"]
    assert event["type"] == "approval_request" and event["action"] == "place_order"
    assert "confirmation_id" not in response.text and "lat" not in event["address"] and "lng" not in event["address"]
    with session_scope() as session:
        restaurant = session.scalar(select(Restaurant.name).join(Dish, Dish.restaurant_id == Restaurant.id)
                                    .where(Dish.id == dish))
    assert event["restaurant_name"] == restaurant
    assert event["address"] == {"label": "Default", "address_line": None, "city": "Bengaluru"}
    assert set(event["limits"]) == {"budget_limit", "budget_source", "eta_limit_minutes", "eta_source"}
    assert [(item["quantity"]) for item in event["items"]] == [2]
    assert {"summary", "expires_at", "total", "delivery_minutes", "warning_codes", "warnings",
            "needs_acknowledgement"} <= set(event)
    action, payload = pending(session_scope, conversation)
    assert action == "place_order" and payload["confirmation_id"]
    # No chat messages were added and no order was placed.
    with session_scope() as session:
        from backend.models import Message
        assert session.scalar(select(func.count()).select_from(Message)
                              .where(Message.conversation_id == conversation)) == 0
    assert orders(session_scope, user_id) == 0


@pytest.mark.neon
def test_confirm_after_review_places_the_order_with_the_new_order_placed_fields(review_env):
    _, session_scope, rest, new_user, conversation_for, add, review = review_env
    token, user_id = new_user()
    dish = eligible_dishes(session_scope)[0]
    conversation = conversation_for(token)
    add(token, dish)
    approval = review(token, conversation).json()["events"][0]
    response = rest.post(f"/api/chat/{conversation}/approve", headers=bearer(token),
                         json={"acknowledge_warnings": approval["needs_acknowledgement"]})
    assert response.status_code == 200, response.text
    placed = next(e for e in response.json()["events"] if e["type"] == "order_placed")
    assert {"order_id", "status", "total", "delivery_minutes"} <= set(placed) and placed["status"] == "PLACED"
    assert placed["restaurant_name"] == approval["restaurant_name"] and placed["address"] == approval["address"]
    assert placed["items"] == approval["items"]
    assert orders(session_scope, user_id) == 1


@pytest.mark.neon
def test_a_rest_cart_change_after_review_makes_confirm_return_cart_changed(review_env):
    # The cart panel's three changes (quantity, add, remove) each void the reviewed order.
    _, session_scope, rest, new_user, conversation_for, add, review = review_env
    token, user_id = new_user()
    dish = eligible_dishes(session_scope)[0]
    conversation = conversation_for(token)
    add(token, dish)
    changes = [
        ("PUT", f"/api/cart/items/{dish}", {"quantity": 2}),
        ("POST", "/api/cart/items", {"dish_id": dish, "quantity": 1}),
        ("DELETE", f"/api/cart/items/{dish}", None),
    ]
    for method, path, body in changes:
        assert review(token, conversation).status_code == 200
        response = rest.request(method, path, headers=bearer(token), **({"json": body} if body is not None else {}))
        assert response.status_code == 200, (method, response.text)
        response = rest.post(f"/api/chat/{conversation}/approve", headers=bearer(token),
                             json={"acknowledge_warnings": True})
        assert response.status_code == 200, (method, response.text)
        events = response.json()["events"]
        assert events[0]["type"] == "approval_invalid" and events[0]["code"] == "CART_CHANGED", (method, events)
        assert "order_placed" not in [event["type"] for event in events], method
        assert orders(session_scope, user_id) == 0, method


@pytest.mark.neon
def test_review_twice_replaces_the_first_which_can_no_longer_be_confirmed(review_env):
    settings, session_scope, rest, new_user, conversation_for, add, review = review_env
    token, user_id = new_user()
    dish = eligible_dishes(session_scope)[0]
    conversation = conversation_for(token)
    add(token, dish)
    review(token, conversation)
    first = pending(session_scope, conversation)[1]["confirmation_id"]
    assert review(token, conversation).status_code == 200
    second = pending(session_scope, conversation)[1]["confirmation_id"]
    assert first != second
    with session_scope() as session:
        old = session.get(OrderConfirmation, first)
        assert old.used_at is None and old.expires_at - old.created_at <= __import__("datetime").timedelta(minutes=5)
        # The old confirmation is superseded: placing it directly is refused.
        from backend.services import checkout
        from backend.services.catalogue import CatalogueError
        with pytest.raises(CatalogueError) as error:
            checkout.validate_confirmation(session, token, settings, first)
        assert error.value.code == "CONFIRMATION_SUPERSEDED"
    response = rest.post(f"/api/chat/{conversation}/approve", headers=bearer(token), json={"acknowledge_warnings": True})
    assert any(e["type"] == "order_placed" for e in response.json()["events"])
    with session_scope() as session:
        assert session.get(OrderConfirmation, first).used_at is None
        assert session.get(OrderConfirmation, second).used_at is not None
    assert orders(session_scope, user_id) == 1


@pytest.mark.neon
def test_a_conversation_allergy_blocks_review_with_the_allergen_failure(review_env):
    settings, session_scope, rest, new_user, conversation_for, add, review = review_env
    token, user_id = new_user()
    dish = eligible_dishes(session_scope)[0]  # Lists dairy.
    conversation = conversation_for(token)
    with session_scope() as session:
        conversations.add_chat_allergy(session, token, settings, conversation, "dairy")
        session.commit()
    add(token, dish)  # The REST cart has no conversation, so it accepts the dish.
    response = review(token, conversation)
    assert response.status_code == 409 and response.json()["detail"]["code"] == "ALLERGEN_VIOLATION"
    assert pending(session_scope, conversation) == (None, None) and orders(session_scope, user_id) == 0


@pytest.mark.neon
def test_empty_cart_and_closed_restaurant_keep_their_preview_codes(review_env):
    _, session_scope, rest, new_user, conversation_for, add, review = review_env
    token, _ = new_user()
    conversation = conversation_for(token)
    response = review(token, conversation)
    assert response.status_code == 409 and response.json()["detail"] == {
        "code": "EMPTY_CART", "message": "Add an item before previewing an order."}
    dish = eligible_dishes(session_scope)[0]
    add(token, dish)
    with session_scope() as session:
        restaurant = session.scalar(select(Restaurant).join(Dish, Dish.restaurant_id == Restaurant.id)
                                    .where(Dish.id == dish))
        restaurant.is_open = False
        session.commit()
    response = review(token, conversation)
    assert response.status_code == 409 and response.json()["detail"]["code"] == "RESTAURANT_CLOSED"
    assert pending(session_scope, conversation) == (None, None)


@pytest.mark.neon
def test_over_2000_gives_high_value_that_needs_acknowledgement(review_env):
    _, session_scope, rest, new_user, conversation_for, add, review = review_env
    token, _ = new_user(budget=5000)
    dish = eligible_dishes(session_scope)[0]
    price = dish_price(session_scope, dish)
    quantity = math.floor(Decimal(2001) / price) + 1
    assert price * quantity < 5000
    conversation = conversation_for(token)
    add(token, dish, quantity)
    event = review(token, conversation).json()["events"][0]
    assert "HIGH_VALUE" in event["warning_codes"] and event["needs_acknowledgement"] is True
    assert any("2,000" in line for line in event["warnings"])


@pytest.mark.neon
def test_request_budget_and_delivery_limits_apply_and_are_shown(review_env):
    settings, session_scope, rest, new_user, conversation_for, add, review = review_env
    token, _ = new_user()
    dish = eligible_dishes(session_scope)[0]
    price = dish_price(session_scope, dish)
    conversation = conversation_for(token)
    add(token, dish)
    with session_scope() as session:
        CartService(session, token, settings).update_constraints(
            {"budget_limit": str(price + 50), "eta_limit_minutes": 120})
        session.commit()
    event = review(token, conversation).json()["events"][0]
    assert event["limits"] == {"budget_limit": f"{price + 50:.2f}", "budget_source": "request",
                               "eta_limit_minutes": 120, "eta_source": "request"}
    # The limits are rechecked at review: a dearer dish now breaks the hard budget...
    with session_scope() as session:
        session.get(Dish, dish).price = price + 100
        session.commit()
    response = review(token, conversation)
    assert response.status_code == 409 and response.json()["detail"]["code"] == "BUDGET_EXCEEDED"
    # ...and a slower one breaks the delivery-time limit.
    with session_scope() as session:
        row = session.get(Dish, dish)
        row.price, row.prep_minutes = price, 500
        session.commit()
    response = review(token, conversation)
    assert response.status_code == 409 and response.json()["detail"]["code"] == "ETA_EXCEEDED"
    assert pending(session_scope, conversation)[0] == "place_order"  # The earlier good review is still the pending one.


@pytest.mark.neon
def test_another_users_conversation_and_another_users_or_unknown_address_are_404(review_env):
    _, session_scope, rest, new_user, conversation_for, add, review = review_env
    token, _ = new_user()
    other, _ = new_user()
    mine = conversation_for(token)
    theirs = conversation_for(other)
    add(token, eligible_dishes(session_scope)[0])
    for conversation in (theirs, str(uuid4())):
        response = review(token, conversation)
        assert response.status_code == 404 and response.json()["detail"]["code"] == "CONVERSATION_NOT_FOUND"
    foreign = rest.get("/api/addresses", headers=bearer(other)).json()[0]["id"]
    for address in (foreign, str(uuid4())):
        response = review(token, mine, {"address_id": address})
        assert response.status_code == 404 and response.json()["detail"]["code"] == "ADDRESS_NOT_FOUND"
    assert pending(session_scope, mine) == (None, None)
    for body in ({"confirmation_id": str(uuid4())}, {"total": "1"}):
        assert review(token, mine, body).status_code == 422
    assert rest.post(f"/api/chat/{mine}/review").status_code == 401
    own = rest.get("/api/addresses", headers=bearer(token)).json()[0]["id"]
    assert review(token, mine, {"address_id": own}).status_code == 200


@pytest.mark.neon
def test_review_with_the_second_address_previews_and_stores_that_address(review_env):
    _, session_scope, rest, new_user, conversation_for, add, review = review_env
    token, _ = new_user()  # Saved address: "Default", Bengaluru.
    office = rest.post("/api/addresses", headers=bearer(token),
                       json={"label": "Office", "address_line": "4 Residency Road", "city": "Bengaluru"})
    assert office.status_code == 201, office.text
    office = office.json()["id"]
    home = next(a["id"] for a in rest.get("/api/addresses", headers=bearer(token)).json() if a["label"] == "Default")
    conversation = conversation_for(token)
    add(token, eligible_dishes(session_scope)[0])

    event = review(token, conversation, {"address_id": office}).json()["events"][0]
    assert event["address"] == {"label": "Office", "address_line": "4 Residency Road", "city": "Bengaluru"}
    # Read the pending id first: session_scope holds a non-reentrant lock, so it must not nest.
    confirmation = pending(session_scope, conversation)[1]["confirmation_id"]
    with session_scope() as session:
        assert str(session.get(OrderConfirmation, confirmation).address_id) == office

    # Reviewing with the first address switches back: the address comes from the request.
    event = review(token, conversation, {"address_id": home}).json()["events"][0]
    assert event["address"]["label"] == "Default"
    # Read the pending id first: session_scope holds a non-reentrant lock, so it must not nest.
    confirmation = pending(session_scope, conversation)[1]["confirmation_id"]
    with session_scope() as session:
        assert str(session.get(OrderConfirmation, confirmation).address_id) == home
