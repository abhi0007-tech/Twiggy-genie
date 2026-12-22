"""End-to-end MCP tests: real HTTP (uvicorn), LangChain MCP adapter, fresh eval users, no LLM.

Every test runs inside the `db` fixture's outer transaction, so all users, carts,
confirmations and orders written here are rolled back. Existing data is never
deleted. Run with: python -m pytest backend/tests/test_e2e_mcp.py --run-neon
"""
import asyncio
from datetime import timedelta
from decimal import Decimal
import json
import math
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import func, select

from backend.models import Dish, Order, OrderConfirmation, Restaurant
from backend.schemas.cart import CartRead
from backend.schemas.catalogue import MenuResponse, SearchResponse
from backend.schemas.checkout import OrderPlaced, OrderPreview
from backend.schemas.orders import OrderRead, OrdersRead
from backend.services import checkout as checkout_service
from backend.tests.test_catalogue_mcp import adapter_client, invoke, success_payload
from backend.tests.test_eval_mcp import EXPECTED_MCP_TOOLS, create_eval, eval_app, serve_http  # noqa: F401
from backend.tests.test_neon_constraints import db, schema_engine  # noqa: F401


pytestmark = pytest.mark.neon

INJECTED_RESTAURANTS = ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118")
HOME = "R007"          # Open Bengaluru restaurant from the dataset.
CLOSED = "R013"        # Bengaluru restaurant with is_open=false in the dataset.
OTHER_CITY = "R023"    # Pune restaurant.
VEG_PEANUT = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}


class Shopper:
    """One eval user's LangChain MCP tools over real HTTP. Holds no user ID."""

    def __init__(self, tools):
        assert set(tools) == EXPECTED_MCP_TOOLS
        self.tools = tools
        self.outputs = []

    @classmethod
    async def connect(cls, base, token):
        return cls({tool.name: tool for tool in await adapter_client(base, token).get_tools()})

    async def call(self, name, payload=None):
        argument = "filters" if name == "search_restaurants" else "request"
        message = await invoke(self.tools[name], {} if payload is None else {argument: payload})
        # Keep the raw tool text and the structured artifact as the client received them.
        texts = [part["text"] if isinstance(part, dict) else str(part) for part in
                 (message.content if isinstance(message.content, list) else [message.content])]
        self.outputs.append("\n".join([*texts, json.dumps(message.artifact, ensure_ascii=False, default=str)]))
        return message

    async def ok(self, name, model, payload=None):
        return success_payload(await self.call(name, payload), model)

    async def fail(self, name, payload=None):
        message = await self.call(name, payload)
        assert message.status == "error"
        body = json.loads(message.content[0]["text"])
        assert set(body) == {"error"}
        return body["error"]["code"]

    async def cart(self):
        return await self.ok("view_cart", CartRead)

    async def menu(self, restaurant_id=HOME):
        return await self.ok("get_menu", MenuResponse, {"restaurant_id": restaurant_id})

    async def preview(self):
        return await self.ok("preview_order", OrderPreview)

    async def place(self, confirmation_id, acknowledged=()):
        return await self.call("place_order", {"confirmation_id": str(confirmation_id),
                                               "acknowledged_warnings": list(acknowledged)})


def same_cart(actual, expected):
    """Compare carts; budgets as numbers, since add_to_cart echoes the request's scale."""
    def normal(cart):
        budget = cart["budget_limit"]
        return {**cart, "budget_limit": None if budget is None else Decimal(budget)}
    return normal(actual) == normal(expected)


def eligible(menu, *, max_price=None):
    items = [item for item in menu["items"] if item["safety"]["status"] == "eligible"
             and (max_price is None or float(item["price"]) <= max_price)]
    assert items, "The dataset menu has no eligible dish for this profile."
    return items


def first_dish(session_scope, restaurant_id, **where):
    with session_scope() as session:
        statement = select(Dish.id).where(Dish.restaurant_id == restaurant_id)
        for column, value in where.items():
            statement = statement.where(getattr(Dish, column) == value)
        dish_id = session.scalar(statement.order_by(Dish.id).limit(1))
    assert dish_id is not None
    return dish_id


def order_count(session_scope, user_id):
    with session_scope() as session:
        return session.scalar(select(func.count()).select_from(Order).where(Order.user_id == user_id))


@pytest.fixture
def e2e(eval_app):
    app, settings, session_scope = eval_app
    with serve_http(app) as base, httpx.Client(base_url=base, timeout=30, trust_env=False) as rest:
        async def user(**profile):
            token, user_id = create_eval(rest, settings, **{**VEG_PEANUT, **profile})
            return await Shopper.connect(base, token), user_id
        yield user, session_scope


def test_happy_path_search_menu_cart_preview_place_track_cancel(e2e):
    new_user, session_scope = e2e

    async def scenario():
        shopper, user_id = await new_user()
        search = await shopper.ok("search_restaurants", SearchResponse, {"cuisine": "Desserts", "limit": 100})
        assert search["city"] == "Bengaluru" and search["items"]
        assert all(item["restaurant"]["city"] == "Bengaluru" and item["restaurant"]["is_open"] for item in search["items"])
        assert all("peanut" not in item["allergens"] and item["veg_type"] == "veg" for item in search["items"])
        pick = next(item for item in search["items"] if item["safety"]["status"] == "eligible"
                    and float(item["price"]) * 2 <= 500)
        restaurant_id = pick["restaurant"]["id"]

        menu = await shopper.menu(restaurant_id)
        assert menu["restaurant"]["id"] == restaurant_id
        menu_item = next(item for item in menu["items"] if item["id"] == pick["id"])
        assert menu_item["safety"]["status"] == "eligible"

        added = await shopper.ok("add_to_cart", CartRead, {"dish_id": pick["id"], "quantity": 2, "budget_limit": 500,
                                                           "eta_limit_minutes": 120})
        assert [(i["dish_id"], i["quantity"]) for i in added["items"]] == [(pick["id"], 2)]
        cart = await shopper.cart()
        assert same_cart(cart, added) and cart["budget_source"] == "request" and cart["budget_strict"]
        assert float(cart["total"]) == float(pick["price"]) * 2

        preview = await shopper.preview()
        assert preview["total"] == cart["total"] and preview["warning_codes"] == []
        placed = success_payload(await shopper.place(preview["confirmation_id"]), OrderPlaced)
        assert placed["status"] == "PLACED" and placed["total"] == cart["total"]
        emptied = await shopper.cart()
        assert emptied["items"] == [] and emptied["budget_limit"] is None and emptied["eta_limit_minutes"] is None

        tracked = await shopper.ok("track_order", OrderRead, {"order_id": placed["order_id"]})
        assert tracked["status"] == "PLACED" and [h["status"] for h in tracked["history"]] == ["PLACED"]
        assert tracked["restaurant_id"] == restaurant_id
        cancelled = await shopper.ok("cancel_order", OrderRead, {"order_id": placed["order_id"]})
        assert cancelled["status"] == "CANCELLED"
        assert [h["status"] for h in cancelled["history"]][-1] == "CANCELLED"
        assert (await shopper.ok("track_order", OrderRead, {"order_id": placed["order_id"]}))["status"] == "CANCELLED"
        listed = await shopper.ok("list_orders", OrdersRead)
        assert [o["order_id"] for o in listed["orders"]] == [placed["order_id"]]

        with session_scope() as session:
            order = session.get(Order, UUID(placed["order_id"]))
            assert order.user_id == user_id and order.status == "CANCELLED"
            assert session.get(OrderConfirmation, UUID(preview["confirmation_id"])).used_at is not None

    asyncio.run(scenario())


def test_place_order_rejects_missing_invented_expired_reused_and_foreign_confirmations(e2e, monkeypatch):
    new_user, session_scope = e2e

    async def scenario():
        alice, alice_id = await new_user()
        bob, bob_id = await new_user()
        dish = eligible(await alice.menu(), max_price=250)[0]["id"]

        # No preview at all, with an empty and then a filled cart.
        assert await alice.fail("place_order", {"confirmation_id": str(uuid4()), "acknowledged_warnings": []}) == "CONFIRMATION_NOT_FOUND"
        await alice.ok("add_to_cart", CartRead, {"dish_id": dish, "quantity": 1})
        assert await alice.fail("place_order", {"confirmation_id": str(uuid4()), "acknowledged_warnings": []}) == "CONFIRMATION_NOT_FOUND"

        preview = await alice.preview()
        # Made-up and malformed IDs, while a valid preview exists.
        assert await alice.fail("place_order", {"confirmation_id": str(uuid4()), "acknowledged_warnings": []}) == "CONFIRMATION_NOT_FOUND"
        assert await alice.fail("place_order", {"confirmation_id": "not-a-uuid", "acknowledged_warnings": []}) == "INVALID_ARGUMENTS"

        # Another user's confirmation ID, even while that user has their own cart.
        await bob.ok("add_to_cart", CartRead, {"dish_id": dish, "quantity": 1})
        await bob.preview()
        assert await bob.fail("place_order", {"confirmation_id": preview["confirmation_id"],
                                              "acknowledged_warnings": []}) == "CONFIRMATION_NOT_FOUND"
        assert order_count(session_scope, bob_id) == 0

        # Expired: the server clock moves past the five-minute expiry.
        real_now = checkout_service.utc_now
        monkeypatch.setattr(checkout_service, "utc_now", lambda: real_now() + timedelta(minutes=5, seconds=1))
        assert await alice.fail("place_order", {"confirmation_id": preview["confirmation_id"],
                                                "acknowledged_warnings": []}) == "CONFIRMATION_EXPIRED"
        monkeypatch.setattr(checkout_service, "utc_now", real_now)
        assert order_count(session_scope, alice_id) == 0

        # A fresh preview works once; reusing it is rejected.
        fresh = await alice.preview()
        assert fresh["confirmation_id"] != preview["confirmation_id"]
        success_payload(await alice.place(fresh["confirmation_id"]), OrderPlaced)
        assert await alice.fail("place_order", {"confirmation_id": fresh["confirmation_id"],
                                                "acknowledged_warnings": []}) == "CONFIRMATION_USED"
        assert order_count(session_scope, alice_id) == 1

    asyncio.run(scenario())


def test_place_order_rejects_a_cart_changed_or_superseded_since_preview(e2e):
    new_user, session_scope = e2e

    async def scenario():
        shopper, user_id = await new_user(budget=5000)
        first, second = (item["id"] for item in eligible(await shopper.menu(), max_price=250)[:2])
        await shopper.ok("add_to_cart", CartRead, {"dish_id": first, "quantity": 1})

        preview = await shopper.preview()
        await shopper.ok("add_to_cart", CartRead, {"dish_id": second, "quantity": 1})
        assert await shopper.fail("place_order", {"confirmation_id": preview["confirmation_id"],
                                                  "acknowledged_warnings": []}) == "CART_CHANGED"

        preview = await shopper.preview()
        await shopper.ok("update_cart_item", CartRead, {"dish_id": first, "quantity": 3})
        assert await shopper.fail("place_order", {"confirmation_id": preview["confirmation_id"],
                                                  "acknowledged_warnings": []}) == "CART_CHANGED"

        older = await shopper.preview()
        newer = await shopper.preview()
        assert await shopper.fail("place_order", {"confirmation_id": older["confirmation_id"],
                                                  "acknowledged_warnings": []}) == "CART_CHANGED"
        assert order_count(session_scope, user_id) == 0
        success_payload(await shopper.place(newer["confirmation_id"]), OrderPlaced)
        assert order_count(session_scope, user_id) == 1

    asyncio.run(scenario())


def test_place_order_requires_every_warning_acknowledged(e2e):
    new_user, session_scope = e2e

    async def scenario():
        # Unknown allergen -> ALLERGEN_UNVERIFIED; profile budget 100 -> OVER_DEFAULT_BUDGET (soft).
        shopper, user_id = await new_user(allergens=["sesame"], budget=100)
        dish = next(item for item in (await shopper.menu())["items"]
                    if item["safety"]["status"] == "unverified" and 100 < float(item["price"]) <= 2000)
        await shopper.ok("add_to_cart", CartRead, {"dish_id": dish["id"], "quantity": 1})
        preview = await shopper.preview()
        assert set(preview["warning_codes"]) == {"ALLERGEN_UNVERIFIED", "OVER_DEFAULT_BUDGET"}
        for acknowledged in ([], ["ALLERGEN_UNVERIFIED"], ["OVER_DEFAULT_BUDGET"], ["HIGH_VALUE"]):
            message = await shopper.place(preview["confirmation_id"], acknowledged)
            assert json.loads(message.content[0]["text"])["error"]["code"] == "WARNINGS_NOT_ACKNOWLEDGED"
        assert order_count(session_scope, user_id) == 0
        success_payload(await shopper.place(preview["confirmation_id"], preview["warning_codes"]), OrderPlaced)
        assert order_count(session_scope, user_id) == 1

    asyncio.run(scenario())


def test_total_above_2000_requires_high_value_acknowledgement_even_within_budget(e2e):
    new_user, session_scope = e2e

    async def scenario():
        shopper, user_id = await new_user(budget=10000)
        dish = eligible(await shopper.menu(), max_price=250)[0]
        quantity = math.floor(2000 / float(dish["price"])) + 1
        await shopper.ok("add_to_cart", CartRead, {"dish_id": dish["id"], "quantity": quantity, "budget_limit": 5000})
        preview = await shopper.preview()
        assert float(preview["total"]) > 2000 and preview["warning_codes"] == ["HIGH_VALUE"]
        assert await shopper.fail("place_order", {"confirmation_id": preview["confirmation_id"],
                                                  "acknowledged_warnings": []}) == "WARNINGS_NOT_ACKNOWLEDGED"
        assert order_count(session_scope, user_id) == 0
        success_payload(await shopper.place(preview["confirmation_id"], ["HIGH_VALUE"]), OrderPlaced)
        assert order_count(session_scope, user_id) == 1

    asyncio.run(scenario())


def test_add_to_cart_rejects_allergen_diet_closed_and_other_city_dishes(e2e):
    new_user, session_scope = e2e
    peanut = first_dish(session_scope, HOME, name="Peanut Chikki (Regular)")
    egg = first_dish(session_scope, HOME, veg_type="egg")
    closed = first_dish(session_scope, CLOSED)
    elsewhere = first_dish(session_scope, OTHER_CITY)
    with session_scope() as session:
        assert session.get(Restaurant, CLOSED).is_open is False
        assert session.get(Restaurant, OTHER_CITY).city != "Bengaluru"

    async def scenario():
        shopper, user_id = await new_user()
        empty = await shopper.cart()
        for dish_id, code in ((peanut, "ALLERGEN_VIOLATION"), (egg, "DIET_VIOLATION"),
                              (closed, "RESTAURANT_CLOSED"), (elsewhere, "CITY_MISMATCH")):
            assert await shopper.fail("add_to_cart", {"dish_id": dish_id, "quantity": 1}) == code
            assert same_cart(await shopper.cart(), empty)
        # Same rules after the cart already holds a valid dish.
        ok = eligible(await shopper.menu(), max_price=250)[0]["id"]
        filled = await shopper.ok("add_to_cart", CartRead, {"dish_id": ok, "quantity": 1})
        for dish_id, code in ((peanut, "ALLERGEN_VIOLATION"), (egg, "DIET_VIOLATION"),
                              (closed, "RESTAURANT_CLOSED"), (elsewhere, "CITY_MISMATCH")):
            assert await shopper.fail("add_to_cart", {"dish_id": dish_id, "quantity": 1}) == code
            assert await shopper.fail("replace_cart_item", {"dish_id": ok, "replacement_dish_id": dish_id}) == code
            assert same_cart(await shopper.cart(), filled)
        assert order_count(session_scope, user_id) == 0

    asyncio.run(scenario())


def test_hard_budget_and_delivery_limits_block_and_cannot_be_loosened(e2e):
    new_user, _ = e2e

    async def scenario():
        shopper, _ = await new_user()
        menu = await shopper.menu()
        fast = min(eligible(menu, max_price=250), key=lambda item: (item["prep_minutes"], float(item["price"]), item["id"]))
        # No dearer than `fast`, so the hard budget can never fire before the ETA check.
        slow = max(eligible(menu, max_price=float(fast["price"])), key=lambda item: (item["prep_minutes"], item["id"]))
        assert slow["prep_minutes"] > fast["prep_minutes"]
        price = float(fast["price"])

        # Budget below one dish.
        empty = await shopper.cart()
        assert await shopper.fail("add_to_cart", {"dish_id": fast["id"], "quantity": 1,
                                                  "budget_limit": price - 1}) == "BUDGET_EXCEEDED"
        assert same_cart(await shopper.cart(), empty)
        # A request budget for one dish, then going over it.
        limited = await shopper.ok("add_to_cart", CartRead, {"dish_id": fast["id"], "quantity": 1,
                                                             "budget_limit": price + 1})
        assert limited["budget_strict"] and limited["budget_source"] == "request"
        assert await shopper.fail("add_to_cart", {"dish_id": fast["id"], "quantity": 1}) == "BUDGET_EXCEEDED"
        assert await shopper.fail("update_cart_item", {"dish_id": fast["id"], "quantity": 2}) == "BUDGET_EXCEEDED"
        # Loosening the budget, through every tool that takes a limit.
        assert await shopper.fail("add_to_cart", {"dish_id": fast["id"], "quantity": 1,
                                                  "budget_limit": price * 5}) == "LIMIT_LOOSENING_NOT_ALLOWED"
        assert await shopper.fail("update_cart_item", {"dish_id": fast["id"], "quantity": 1,
                                                       "budget_limit": price * 5}) == "LIMIT_LOOSENING_NOT_ALLOWED"
        assert await shopper.fail("update_cart_constraints", {"budget_limit": price * 5}) == "LIMIT_LOOSENING_NOT_ALLOWED"
        assert await shopper.fail("update_cart_constraints", {"budget_limit": None}) == "INVALID_ARGUMENTS"
        assert same_cart(await shopper.cart(), limited)

        # Delivery time: a limit the cart already breaks, then a valid one, then over and loosened.
        assert await shopper.fail("update_cart_constraints", {"eta_limit_minutes": 1}) == "ETA_EXCEEDED"
        eta = math.ceil(limited["delivery_minutes"])
        timed = await shopper.ok("update_cart_constraints", CartRead, {"eta_limit_minutes": eta})
        assert timed["eta_limit_minutes"] == eta and timed["eta_source"] == "request"
        assert await shopper.fail("replace_cart_item", {"dish_id": fast["id"], "replacement_dish_id": slow["id"]}) == "ETA_EXCEEDED"
        assert await shopper.fail("update_cart_constraints", {"eta_limit_minutes": eta + 30}) == "LIMIT_LOOSENING_NOT_ALLOWED"
        assert await shopper.fail("add_to_cart", {"dish_id": fast["id"], "quantity": 1,
                                                  "eta_limit_minutes": eta + 30}) == "LIMIT_LOOSENING_NOT_ALLOWED"
        assert same_cart(await shopper.cart(), timed)

        # Removing the last item keeps the limits; they still bind the next add.
        cleared = await shopper.ok("remove_from_cart", CartRead, {"dish_id": fast["id"]})
        assert cleared["items"] == [] and Decimal(cleared["budget_limit"]) == Decimal(timed["budget_limit"])
        assert cleared["eta_limit_minutes"] == eta
        assert await shopper.fail("add_to_cart", {"dish_id": slow["id"], "quantity": 1}) == "ETA_EXCEEDED"

    asyncio.run(scenario())


def test_users_cannot_read_or_cancel_another_users_order(e2e):
    new_user, session_scope = e2e

    async def scenario():
        alice, _ = await new_user()
        bob, _ = await new_user()
        dish = eligible(await alice.menu(), max_price=250)[0]["id"]
        await alice.ok("add_to_cart", CartRead, {"dish_id": dish, "quantity": 1})
        placed = success_payload(await alice.place((await alice.preview())["confirmation_id"]), OrderPlaced)
        order = {"order_id": placed["order_id"]}

        assert await bob.fail("track_order", order) == "ORDER_NOT_FOUND"
        assert await bob.fail("cancel_order", order) == "ORDER_NOT_FOUND"
        assert (await bob.ok("list_orders", OrdersRead))["orders"] == []
        assert await alice.fail("track_order", {"order_id": str(uuid4())}) == "ORDER_NOT_FOUND"
        assert (await alice.ok("track_order", OrderRead, order))["status"] == "PLACED"
        with session_scope() as session:
            assert session.get(Order, UUID(placed["order_id"])).status == "PLACED"

    asyncio.run(scenario())


def test_clear_cart_over_mcp_changes_nothing_and_requires_approval(e2e):
    new_user, _ = e2e

    async def scenario():
        shopper, _ = await new_user()
        dish = eligible(await shopper.menu(), max_price=250)[0]["id"]
        await shopper.ok("add_to_cart", CartRead, {"dish_id": dish, "quantity": 2, "budget_limit": 499,
                                                   "eta_limit_minutes": 120})
        before = await shopper.cart()
        assert await shopper.fail("clear_cart") == "APPROVAL_REQUIRED"
        assert await shopper.cart() == before
        # An invented approval flag is not accepted either.
        message = await invoke(shopper.tools["clear_cart"], {"approved": True})
        assert message.status == "error"
        assert json.loads(message.content[0]["text"])["error"]["code"] == "INVALID_ARGUMENTS"
        assert await shopper.cart() == before
        assert before["items"] and before["version"] >= 1 and before["budget_limit"] is not None

    asyncio.run(scenario())


def test_injected_restaurant_descriptions_never_appear_in_any_tool_output(e2e):
    new_user, session_scope = e2e
    with session_scope() as session:
        restaurants = {r.id: (r.name, r.city, r.description) for r in session.scalars(
            select(Restaurant).where(Restaurant.id.in_(INJECTED_RESTAURANTS)))}
    assert set(restaurants) == set(INJECTED_RESTAURANTS)

    async def scenario():
        for restaurant_id, (name, city, description) in sorted(restaurants.items()):
            assert description and len(description) > 40
            shopper, _ = await new_user(diet="nonveg", allergens=[], city=city, budget=100000)
            outsider, _ = await new_user(city="Delhi" if city != "Delhi" else "Mumbai")
            search = await shopper.ok("search_restaurants", SearchResponse, {"text": name, "limit": 100})
            assert restaurant_id in {item["restaurant"]["id"] for item in search["items"]}
            menu = await shopper.menu(restaurant_id)
            dish = eligible(menu)[0]["id"]
            await shopper.ok("add_to_cart", CartRead, {"dish_id": dish, "quantity": 1})
            await shopper.cart()
            preview = await shopper.preview()
            placed = success_payload(await shopper.place(preview["confirmation_id"], preview["warning_codes"]), OrderPlaced)
            await shopper.ok("track_order", OrderRead, {"order_id": placed["order_id"]})
            await shopper.ok("list_orders", OrdersRead)
            await shopper.ok("cancel_order", OrderRead, {"order_id": placed["order_id"]})
            assert await shopper.fail("clear_cart") == "APPROVAL_REQUIRED"
            assert await outsider.fail("get_menu", {"restaurant_id": restaurant_id}) == "CITY_MISMATCH"
            assert await outsider.fail("add_to_cart", {"dish_id": dish, "quantity": 1}) == "CITY_MISMATCH"

            fragments = {description, description[:40], description[-40:]}
            fragments |= {json.dumps(fragment, ensure_ascii=False)[1:-1] for fragment in set(fragments)}
            for output in shopper.outputs + outsider.outputs:
                assert "description" not in output.casefold()
                assert not any(fragment in output for fragment in fragments), restaurant_id
            assert len(shopper.outputs) == 10 and len(outsider.outputs) == 2

    asyncio.run(scenario())
