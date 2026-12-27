"""REST cart routes (backend/api/cart.py) over the shared CartService.

Neon tests write synthetic users, restaurants and dishes inside the test-owned
outer transaction, which is always rolled back. No model is called: the approval
test uses the scripted fake model from the agent tests.
"""
import asyncio
from datetime import datetime, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from backend.agent.graph import ChatUser
from backend.auth import create_access_token
from backend.config import Settings
from backend.models import Address, Cart, CartItem, Dish, Restaurant, User, UserProfile
from backend.tests.test_agent_graph import chat_env, orders  # noqa: F401
from backend.tests.test_approval import cheap_dish, kinds, ordered_cart
from backend.tests.test_auth import auth_context
from backend.tests.test_eval_mcp import bearer, eval_app  # noqa: F401


CART = "/api/cart"
ITEMS = "/api/cart/items"


# Offline: no token is rejected before any database work.

@pytest.mark.parametrize("method,path,body", [
    ("GET", CART, None),
    ("POST", ITEMS, {"dish_id": "D0001", "quantity": 1}),
    ("PUT", f"{ITEMS}/D0001", {"quantity": 1}),
    ("DELETE", f"{ITEMS}/D0001", None),
])
def test_cart_routes_require_a_bearer_token(method, path, body):
    from backend.main import create_app
    with TestClient(create_app(Settings(_env_file=None))) as client:
        response = client.request(method, path, json=body)
        assert response.status_code == 401
        response = client.request(method, path, json=body, headers={"Authorization": "Basic abc"})
        assert response.status_code == 401


# Neon: real CartService rules through HTTP.

@pytest.fixture
def cart_api(db):
    with auth_context(db) as (client, session, settings):
        alice, bob, bare = User(), User(), User()
        session.add_all([alice, bob, bare])
        session.flush()
        session.add_all([
            UserProfile(user_id=alice.id, diet="nonveg", allergens=["peanut"]),
            UserProfile(user_id=bob.id, diet="nonveg", allergens=[]),
        ])
        session.add_all([Address(user_id=user.id, city="Pune", lat=0, lng=0,
                                 created_at=datetime(2020, 1, 1, tzinfo=timezone.utc)) for user in (alice, bob)])
        prefix = "TCA" + uuid4().hex[:12]
        restaurants = []
        for suffix, city, opened in (("A", "Pune", True), ("B", "Pune", True), ("C", "Delhi", True), ("D", "Pune", False)):
            restaurants.append(Restaurant(id=prefix + suffix, name=prefix + suffix, city=city, cuisine="Indian",
                                          description="SYNTHETIC_DESCRIPTION_DO_NOT_EXPOSE", lat=0, lng=0, rating=4,
                                          open_hours="10:00-23:00", is_open=opened, price_band=1))
        session.add_all(restaurants)
        session.flush()
        dishes = {}
        for key, restaurant, allergens, price in (
            ("plain", 0, [], 100), ("peanut", 0, ["peanut"], 120), ("other_restaurant", 1, [], 50),
            ("other_city", 2, [], 50), ("closed", 3, [], 50),
        ):
            dish = Dish(id=f"{prefix}{len(dishes) + 1}", restaurant_id=restaurants[restaurant].id, name=f"Synthetic {key}",
                        veg_type="veg", jain_friendly=True, allergens=allergens, spice_level=0, price=price,
                        prep_minutes=10, rating=4)
            dishes[key] = dish.id
            session.add(dish)
        session.commit()
        headers = {name: bearer(create_access_token(user.id, settings))
                   for name, user in (("alice", alice), ("bob", bob), ("bare", bare))}
        yield client, session, headers, dishes, {"alice": alice, "bob": bob}


def stored(session, user):
    """The saved cart row and its items, read straight from the database."""
    session.flush()
    cart = session.execute(select(Cart.__table__).where(Cart.user_id == user.id)).one_or_none()
    items = {} if cart is None else dict(session.execute(
        select(CartItem.dish_id, CartItem.quantity).where(CartItem.cart_id == cart.id)).all())
    return cart, items


def code(response):
    return response.json()["detail"]["code"]


@pytest.mark.neon
def test_empty_cart_is_an_empty_cart_object(cart_api):
    client, *_ = cart_api
    response = client.get(CART, headers=cart_api[2]["alice"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["items"] == [] and body["id"] is None and body["version"] == 0
    assert body["total"] == "0.00" and body["city"] == "Pune" and body["restaurant_id"] is None
    assert body["budget_limit"] is None and body["eta_limit_minutes"] is None


@pytest.mark.neon
def test_a_user_without_a_profile_gets_the_service_code(cart_api):
    client, _, headers, *_ = cart_api
    response = client.get(CART, headers=headers["bare"])
    assert response.status_code == 404 and code(response) == "PROFILE_REQUIRED"


@pytest.mark.neon
def test_add_update_and_remove(cart_api):
    client, session, headers, dishes, users = cart_api
    alice, dish = headers["alice"], dishes["plain"]

    response = client.post(ITEMS, headers=alice, json={"dish_id": dish, "quantity": 2})
    assert response.status_code == 200, response.text
    body = response.json()
    assert [(i["dish_id"], i["quantity"]) for i in body["items"]] == [(dish, 2)]
    assert body["total"] == "200.00" and body["version"] == 1 and body["items"][0]["safety"]["status"] == "eligible"

    # Adding again merges, as through MCP.
    assert client.post(ITEMS, headers=alice, json={"dish_id": dish, "quantity": 1}).json()["items"][0]["quantity"] == 3

    # PUT sets the exact quantity.
    response = client.put(f"{ITEMS}/{dish}", headers=alice, json={"quantity": 5})
    assert response.status_code == 200 and response.json()["items"][0]["quantity"] == 5
    assert stored(session, users["alice"])[1] == {dish: 5}
    assert client.get(CART, headers=alice).json()["items"][0]["quantity"] == 5

    response = client.delete(f"{ITEMS}/{dish}", headers=alice)
    assert response.status_code == 200 and response.json()["items"] == []
    cart, items = stored(session, users["alice"])
    assert items == {} and cart.version == 4

    # Changing an item that is not in the cart is the service's own code.
    response = client.put(f"{ITEMS}/{dish}", headers=alice, json={"quantity": 1})
    assert response.status_code == 404 and code(response) == "CART_ITEM_NOT_FOUND"
    response = client.post(ITEMS, headers=alice, json={"dish_id": "NOPE" + uuid4().hex[:8], "quantity": 1})
    assert response.status_code == 404 and code(response) == "DISH_NOT_FOUND"


@pytest.mark.neon
@pytest.mark.parametrize("dish,expected", [
    ("other_restaurant", "RESTAURANT_MISMATCH"),
    ("peanut", "ALLERGEN_VIOLATION"),
    ("closed", "RESTAURANT_CLOSED"),
    ("other_city", "CITY_MISMATCH"),
])
def test_rule_rejections_use_the_service_codes_and_change_nothing(cart_api, dish, expected):
    client, session, headers, dishes, users = cart_api
    assert client.post(ITEMS, headers=headers["alice"], json={"dish_id": dishes["plain"], "quantity": 1}).status_code == 200
    before = stored(session, users["alice"])

    response = client.post(ITEMS, headers=headers["alice"], json={"dish_id": dishes[dish], "quantity": 1})
    assert response.status_code == 409, response.text
    detail = response.json()["detail"]
    assert set(detail) == {"code", "message"} and detail["code"] == expected and detail["message"]
    assert stored(session, users["alice"]) == before


@pytest.mark.neon
@pytest.mark.parametrize("quantity", [0, -1, 2147483648])
def test_bad_quantities_are_rejected_by_the_service(cart_api, quantity):
    client, session, headers, dishes, users = cart_api
    alice, dish = headers["alice"], dishes["plain"]
    assert client.post(ITEMS, headers=alice, json={"dish_id": dish, "quantity": 1}).status_code == 200
    before = stored(session, users["alice"])

    for response in (client.post(ITEMS, headers=alice, json={"dish_id": dish, "quantity": quantity}),
                     client.put(f"{ITEMS}/{dish}", headers=alice, json={"quantity": quantity})):
        assert response.status_code == 422 and code(response) == "INVALID_QUANTITY"
    assert stored(session, users["alice"]) == before


@pytest.mark.neon
def test_a_cart_line_holds_at_most_fifty(cart_api):
    client, session, headers, dishes, users = cart_api
    alice, dish = headers["alice"], dishes["plain"]
    response = client.post(ITEMS, headers=alice, json={"dish_id": dish, "quantity": 50})
    assert response.status_code == 200 and response.json()["items"][0]["quantity"] == 50
    before = stored(session, users["alice"])
    for response in (client.post(ITEMS, headers=alice, json={"dish_id": dish, "quantity": 1}),
                     client.put(f"{ITEMS}/{dish}", headers=alice, json={"quantity": 51})):
        assert response.status_code == 422 and code(response) == "INVALID_QUANTITY"
        assert "50" in response.json()["detail"]["message"]
    assert stored(session, users["alice"]) == before


@pytest.mark.neon
@pytest.mark.parametrize("quantity", [True, 1.5, "2", None])
def test_non_integer_quantities_are_rejected(cart_api, quantity):
    client, session, headers, dishes, users = cart_api
    response = client.post(ITEMS, headers=headers["alice"], json={"dish_id": dishes["plain"], "quantity": quantity})
    assert response.status_code == 422
    assert stored(session, users["alice"]) == (None, {})


@pytest.mark.neon
def test_one_user_cannot_read_or_change_another_users_cart(cart_api):
    client, session, headers, dishes, users = cart_api
    dish = dishes["plain"]
    assert client.post(ITEMS, headers=headers["bob"], json={"dish_id": dish, "quantity": 2}).status_code == 200
    bob_before = stored(session, users["bob"])

    # Alice sees only her own (empty) cart, and cannot touch Bob's items.
    assert client.get(CART, headers=headers["alice"]).json()["items"] == []
    response = client.put(f"{ITEMS}/{dish}", headers=headers["alice"], json={"quantity": 9})
    assert response.status_code == 404 and code(response) == "CART_ITEM_NOT_FOUND"
    response = client.delete(f"{ITEMS}/{dish}", headers=headers["alice"])
    assert response.status_code == 404 and code(response) == "CART_ITEM_NOT_FOUND"

    # No caller-chosen user or cart: extra fields and query parameters are refused.
    bob_id = str(users["bob"].id)
    assert client.get(f"{CART}?user_id={bob_id}", headers=headers["alice"]).status_code == 422
    for body in ({"dish_id": dish, "quantity": 1, "user_id": bob_id}, {"dish_id": dish, "quantity": 1, "cart_id": bob_id}):
        assert client.post(ITEMS, headers=headers["alice"], json=body).status_code == 422
    assert stored(session, users["bob"]) == bob_before
    assert stored(session, users["alice"]) == (None, {})


@pytest.mark.neon
def test_bodies_cannot_set_limits(cart_api):
    client, session, headers, dishes, users = cart_api
    alice, dish = headers["alice"], dishes["plain"]
    assert client.post(ITEMS, headers=alice, json={"dish_id": dish, "quantity": 1}).status_code == 200
    before = stored(session, users["alice"])

    attempts = [
        ("POST", ITEMS, {"dish_id": dish, "quantity": 1, "budget_limit": "1000"}),
        ("POST", ITEMS, {"dish_id": dish, "quantity": 1, "eta_limit_minutes": 90}),
        ("PUT", f"{ITEMS}/{dish}", {"quantity": 2, "budget_limit": None}),
        ("PUT", f"{ITEMS}/{dish}", {"quantity": 2, "eta_limit_minutes": 5}),
        ("PUT", f"{ITEMS}/{dish}", {"quantity": 2, "budget_strict": False}),
    ]
    for method, path, body in attempts:
        response = client.request(method, path, headers=alice, json=body)
        assert response.status_code == 422, (body, response.text)
    assert stored(session, users["alice"]) == before


@pytest.mark.neon
def test_a_rest_cart_change_voids_an_earlier_preview(chat_env):
    _, settings, session_scope, rest, new_user, turn = chat_env
    token, user_id = new_user()
    user = ChatUser(user_id=user_id, token=token)
    dish, _ = cheap_dish(session_scope)

    conversation, _ = asyncio.run(ordered_cart(turn, user, dish))
    response = rest.put(f"{ITEMS}/{dish}", headers=bearer(token), json={"quantity": 3})
    assert response.status_code == 200, response.text
    assert response.json()["items"][0]["quantity"] == 3

    response = rest.post(f"/api/chat/{conversation}/approve", headers=bearer(token))
    assert response.status_code == 200, response.text
    events = response.json()["events"]
    assert kinds(events)[0] == "approval_invalid" and events[0]["code"] == "CART_CHANGED"
    assert "order_placed" not in kinds(events)
    assert orders(session_scope, user_id) == 0
