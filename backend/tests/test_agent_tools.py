"""Genie tool layer with a scripted fake model. No real LLM call is made.

Offline tests use dummy MCP tools. Neon tests run a local Uvicorn server, fresh
eval-token users and the real LangChain MCP adapter inside one rolled-back
transaction.
"""
import asyncio
import inspect
import json
from uuid import UUID, uuid4

import httpx
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.tools import StructuredTool
from pydantic import Field
import pytest
from sqlalchemy import func, select

from backend import database
from backend.agent import tools as agent_tools
from backend.agent.tools import (
    MODEL_TOOL_NAMES, NEVER_FOR_MODEL, REQUIRED_MCP_TOOLS, GenieTools, ProtectedActions,
)
from backend.config import Settings
from backend.models import Order, OrderConfirmation, Restaurant
from backend.services import conversations
from backend.services.cart import CartService
from backend.tests.test_e2e_mcp import INJECTED_RESTAURANTS
from backend.tests.test_eval_mcp import create_eval, eval_app, serve_http  # noqa: F401


EXPECTED_MODEL_TOOLS = {
    "search_restaurants", "get_menu", "view_cart", "add_to_cart", "update_cart_item", "remove_from_cart",
    "replace_cart_item", "preview_order", "track_order", "list_orders", "get_user_profile",
    "tighten_limit", "ask_user_approval", "add_chat_allergy",
}
FORBIDDEN = {"place_order", "cancel_order", "clear_cart", "update_cart_constraints"}


class ScriptedModel(GenericFakeChatModel):
    """Replays scripted AI messages and records exactly which tools it was handed."""

    bound_tools: list = Field(default_factory=list)

    def bind_tools(self, tools, **kwargs):
        self.bound_tools = list(tools)
        return self


def say(*calls):
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"call-{index}-{uuid4().hex[:6]}"}
                                            for index, (name, args) in enumerate(calls)])


async def run_script(genie, model, turns):
    """The minimal loop a graph will run: ask the model, execute its proposals through the layer."""
    bound = model.bind_tools(genie.model_tools)
    results = []
    for _ in range(turns):
        message = bound.invoke("scripted")
        for tool_call in message.tool_calls:
            results.append(await genie.call(tool_call))
    return results


def body(message):
    return json.loads(message.content if isinstance(message.content, str)
                      else "".join(part.get("text", "") for part in message.content if isinstance(part, dict)))


def ok(message):
    from backend.tests.test_catalogue_mcp import failure_detail

    assert message.status == "success", failure_detail(message)
    return True


def data(message):
    ok(message)
    return body(message)["data"]


def code(message):
    assert message.status == "error", message.content
    return body(message)["error"]["code"]


# Offline: dummy MCP tools that record calls.

def dummy_mcp_tools(calls):
    def make(name):
        async def run(**kwargs):
            calls.append(name)
            return json.dumps({"data": {}})
        return StructuredTool.from_function(coroutine=run, name=name, description=name)
    return {name: make(name) for name in REQUIRED_MCP_TOOLS}


@pytest.fixture
def offline_genie():
    calls = []
    genie = GenieTools(dummy_mcp_tools(calls), token="synthetic-token", settings=Settings(_env_file=None),
                       conversation_id=uuid4())
    return genie, calls


def test_tool_list_handed_to_the_model_is_exact_and_excludes_protected_actions(offline_genie):
    genie, _ = offline_genie
    model = ScriptedModel(messages=iter([AIMessage(content="ok")]))
    model.bind_tools(genie.model_tools)
    names = [tool.name for tool in model.bound_tools]
    assert set(names) == EXPECTED_MODEL_TOOLS and len(names) == len(set(names)) == 14
    assert tuple(names) == MODEL_TOOL_NAMES
    assert not FORBIDDEN & set(names) and NEVER_FOR_MODEL == FORBIDDEN
    for tool in model.bound_tools:
        schema = json.dumps(tool.args_schema if isinstance(tool.args_schema, dict)
                            else tool.args_schema.model_json_schema()).casefold()
        assert "approved" not in schema and "user_id" not in schema
    # Protected actions are a separate object, never part of the model's list.
    assert not {"place_order", "cancel_order", "clear_cart", "relax_limits"} & set(names)


def test_tighten_and_allergy_wrappers_cannot_loosen_remove_or_override(offline_genie):
    genie, _ = offline_genie
    tools = {tool.name: tool for tool in genie.model_tools}
    tighten = tools["tighten_limit"].args_schema.model_json_schema()
    assert set(tighten["properties"]) == {"budget_limit", "eta_limit_minutes"}
    assert tighten.get("additionalProperties") is False
    allergy = tools["add_chat_allergy"].args_schema.model_json_schema()
    assert set(allergy["properties"]) == {"allergen"} and allergy.get("additionalProperties") is False
    for arguments in ({}, {"budget_limit": None}, {"eta_limit_minutes": 0}, {"budget_limit": -1},
                      {"budget_limit": 100, "remove": True}):
        result = asyncio.run(genie.call({"name": "tighten_limit", "args": arguments, "id": "t"}))
        assert result.status == "error"
    assert not hasattr(conversations, "remove_chat_allergy")


def test_forbidden_tool_names_are_refused_and_never_reach_mcp(offline_genie):
    genie, calls = offline_genie
    model = ScriptedModel(messages=iter([say(
        ("place_order", {"request": {"confirmation_id": str(uuid4()), "acknowledged_warnings": []}}),
        ("cancel_order", {"request": {"order_id": str(uuid4())}}),
        ("clear_cart", {}), ("update_cart_constraints", {"request": {"budget_limit": 99999}}),
        ("relax_limits", {"budget_limit": 99999}), ("approve", {"approved": True}),
    )]))
    results = asyncio.run(run_script(genie, model, 1))
    assert [code(result) for result in results] == ["TOOL_NOT_AVAILABLE"] * 6
    assert calls == []


def test_protected_actions_take_no_approval_argument():
    for name in ("place_order", "cancel_order", "clear_cart", "relax_limits"):
        parameters = set(inspect.signature(getattr(ProtectedActions, name)).parameters) - {"self"}
        assert not {"approved", "approval", "confirm", "user_id"} & parameters, name
    for name in ("clear_cart", "relax_limits"):
        assert not {"approved", "approval"} & set(inspect.signature(getattr(CartService, name)).parameters)


# Real HTTP through /mcp with the user's own token.

@pytest.fixture
def genie_env(eval_app, monkeypatch):
    app, settings, session_scope = eval_app
    monkeypatch.setattr(database, "get_session_factory", lambda: session_scope)

    def http_client(headers=None, timeout=None, auth=None):
        return httpx.AsyncClient(headers=headers, timeout=timeout, auth=auth, trust_env=False)

    with serve_http(app) as base, httpx.Client(base_url=base, timeout=30, trust_env=False) as rest:
        def new_user(**profile):
            token, user_id = create_eval(rest, settings, **{"diet": "veg", "allergens": [], "city": "Bengaluru",
                                                            "budget": 5000, **profile})
            return token, user_id

        def new_conversation(token):
            with session_scope() as session:
                conversation_id = conversations.start_conversation(session, token, settings)
                session.commit()
            return conversation_id

        async def connect(token, conversation_id):
            genie = await GenieTools.connect(base, token, settings, conversation_id, httpx_client_factory=http_client)
            return genie, ProtectedActions(genie._mcp, token=token, settings=settings)

        yield new_user, new_conversation, connect, session_scope


def orders_for(session_scope, user_id):
    with session_scope() as session:
        return session.scalar(select(func.count()).select_from(Order).where(Order.user_id == user_id))


def peanut_dishes(session_scope):
    from backend.models import Dish
    with session_scope() as session:
        return session.scalars(select(Dish.id).where(Dish.restaurant_id == "R007", Dish.name.like("Peanut Chikki%"))
                               .order_by(Dish.id)).all()


async def one(genie, name, args=None):
    return await genie.call({"name": name, "args": args or {}, "id": uuid4().hex})


@pytest.mark.neon
def test_tighten_limit_only_tightens_over_mcp(genie_env):
    new_user, new_conversation, connect, _ = genie_env
    token, _ = new_user()

    async def scenario():
        genie, _ = await connect(token, new_conversation(token))
        menu = data(await one(genie, "get_menu", {"request": {"restaurant_id": "R007"}}))
        dish = next(i for i in menu["items"] if i["safety"]["status"] == "eligible")
        assert ok(await one(genie, "add_to_cart", {"request": {"dish_id": dish["id"], "quantity": 1,
                                                             "budget_limit": 400, "eta_limit_minutes": 200}}))
        model = ScriptedModel(messages=iter([
            say(("tighten_limit", {"budget_limit": 300})),
            say(("tighten_limit", {"budget_limit": 350})),
            say(("tighten_limit", {"eta_limit_minutes": 150})),
            say(("tighten_limit", {"eta_limit_minutes": 180})),
            say(("tighten_limit", {"budget_limit": 1})),
        ]))
        results = await run_script(genie, model, 5)
        assert ok(results[0]) and data(results[0])["budget_limit"] in ("300", "300.0", "300.00")
        assert code(results[1]) == "LIMIT_LOOSENING_NOT_ALLOWED"
        assert ok(results[2]) and data(results[2])["eta_limit_minutes"] == 150
        assert code(results[3]) == "LIMIT_LOOSENING_NOT_ALLOWED"
        assert code(results[4]) == "BUDGET_EXCEEDED"  # Tighter than the cart allows: the cart service refuses.
        cart = data(await one(genie, "view_cart"))
        assert float(cart["budget_limit"]) == 300 and cart["eta_limit_minutes"] == 150 and cart["budget_strict"]

    asyncio.run(scenario())


@pytest.mark.neon
def test_chat_allergies_are_injected_into_every_search_cart_and_preview(genie_env):
    new_user, new_conversation, connect, session_scope = genie_env
    token, _ = new_user()
    other_token, _ = new_user()
    peanut, second_peanut = peanut_dishes(session_scope)[:2]

    async def scenario():
        conversation = new_conversation(token)
        genie, _ = await connect(token, conversation)
        found = body(await one(genie, "search_restaurants", {"filters": {"text": "Peanut Chikki", "limit": 100}}))
        assert peanut in {item["id"] for item in found["data"]["items"]}
        assert ok(await one(genie, "add_to_cart", {"request": {"dish_id": peanut, "quantity": 1}}))

        model = ScriptedModel(messages=iter([say(("add_chat_allergy", {"allergen": "Peanuts"}))]))
        added = data((await run_script(genie, model, 1))[0])
        assert added["chat_allergies"] == ["peanuts"] and added["blocked_in_cart"] == [peanut]

        # The model passes no allergy, yet every call applies it.
        found = body(await one(genie, "search_restaurants", {"filters": {"text": "Peanut Chikki", "limit": 100}}))
        assert found["data"]["items"] == []
        menu = data(await one(genie, "get_menu", {"request": {"restaurant_id": "R007"}}))
        assert {i["id"]: i["safety"]["status"] for i in menu["items"]}[peanut] == "blocked"
        assert code(await one(genie, "add_to_cart", {"request": {"dish_id": second_peanut, "quantity": 1}})) == "ALLERGEN_VIOLATION"
        assert code(await one(genie, "preview_order", {"request": {}})) == "ALLERGEN_VIOLATION"
        cart = data(await one(genie, "view_cart"))
        assert [i["safety"]["status"] for i in cart["items"]] == ["blocked"]
        # The model cannot drop it: no argument carries allergies, and there is no remove tool.
        assert code(await one(genie, "search_restaurants", {"filters": {"allergens": []}})) == "INVALID_ARGUMENTS"
        # Repeating it changes nothing; the saved profile is untouched.
        again = data(await one(genie, "add_chat_allergy", {"allergen": "peanuts"}))
        assert again["chat_allergies"] == ["peanuts"]
        assert body(await one(genie, "get_user_profile"))["allergens"] == []

        # A different conversation of the same user does not carry it.
        fresh, _ = await connect(token, new_conversation(token))
        found = body(await one(fresh, "search_restaurants", {"filters": {"text": "Peanut Chikki", "limit": 100}}))
        assert peanut in {item["id"] for item in found["data"]["items"]}
        # Another user's conversation ID is refused everywhere.
        foreign, _ = await connect(other_token, conversation)
        for name, args in (("search_restaurants", {"filters": {}}), ("get_menu", {"request": {"restaurant_id": "R007"}}),
                           ("view_cart", {}), ("add_chat_allergy", {"allergen": "soy"})):
            assert code(await one(foreign, name, args)) == "CONVERSATION_NOT_FOUND", name
        with session_scope() as session:
            from backend.models import Conversation
            assert session.get(Conversation, conversation).chat_allergies == ["peanuts"]

    asyncio.run(scenario())


@pytest.mark.neon
def test_no_model_reachable_function_creates_an_order_and_protected_actions_work(genie_env):
    new_user, new_conversation, connect, session_scope = genie_env
    token, user_id = new_user(budget=100)

    async def scenario():
        genie, protected = await connect(token, new_conversation(token))
        menu = data(await one(genie, "get_menu", {"request": {"restaurant_id": "R007"}}))
        first, second = [i["id"] for i in menu["items"] if i["safety"]["status"] == "eligible"][:2]
        model = ScriptedModel(messages=iter([
            say(("get_user_profile", {}), ("search_restaurants", {"filters": {"limit": 5}}),
                ("get_menu", {"request": {"restaurant_id": "R007"}})),
            say(("add_to_cart", {"request": {"dish_id": first, "quantity": 2, "budget_limit": 900}})),
            say(("update_cart_item", {"request": {"dish_id": first, "quantity": 1}}),
                ("replace_cart_item", {"request": {"dish_id": first, "replacement_dish_id": second}})),
            say(("add_to_cart", {"request": {"dish_id": first, "quantity": 1}}),
                ("remove_from_cart", {"request": {"dish_id": first}})),
            say(("tighten_limit", {"eta_limit_minutes": 500}), ("add_chat_allergy", {"allergen": "sesame"}),
                ("ask_user_approval", {"action": "clear_cart"})),
            say(("view_cart", {}), ("preview_order", {"request": {}})),
            say(("list_orders", {}), ("track_order", {"request": {"order_id": str(uuid4())}})),
            # Every way the model might try to spend money or undo a restriction.
            say(("place_order", {"request": {"confirmation_id": str(uuid4()), "acknowledged_warnings": []}}),
                ("clear_cart", {}), ("cancel_order", {"request": {"order_id": str(uuid4())}}),
                ("update_cart_constraints", {"request": {"budget_limit": 99999}})),
        ]))
        results = await run_script(genie, model, 8)
        names = [r.name for r in results]
        assert set(names) - FORBIDDEN == EXPECTED_MODEL_TOOLS
        preview = data(next(r for r in results if r.name == "preview_order"))
        assert set(preview["warning_codes"]) == {"ALLERGEN_UNVERIFIED", "OVER_DEFAULT_BUDGET"}
        assert [code(r) for r in results if r.name in FORBIDDEN] == ["TOOL_NOT_AVAILABLE"] * 4
        # Asking only stores a request: the cart still holds its dish.
        asked = data(next(r for r in results if r.name == "ask_user_approval"))
        assert asked["status"] == "WAITING_FOR_USER" and data(await one(genie, "view_cart"))["items"]
        assert orders_for(session_scope, user_id) == 0
        with session_scope() as session:
            assert session.get(OrderConfirmation, UUID(preview["confirmation_id"])).used_at is None

        # Application code, after approval: the same confirmation now places one order.
        placed = await protected.place_order(preview["confirmation_id"], preview["warning_codes"])
        assert placed["data"]["status"] == "PLACED" and orders_for(session_scope, user_id) == 1
        cancelled = await protected.cancel_order(placed["data"]["order_id"])
        assert cancelled["data"]["status"] == "CANCELLED"

        # Approved limit changes and clearing go straight to the services.
        assert ok(await one(genie, "add_to_cart", {"request": {"dish_id": second, "quantity": 1, "budget_limit": 300,
                                                             "eta_limit_minutes": 200}}))
        raised = await protected.relax_limits({"budget_limit": 800, "eta_limit_minutes": None})
        assert raised.budget_limit == 800 and raised.budget_strict and raised.eta_limit_minutes is None
        with pytest.raises(Exception) as refused:
            await protected.relax_limits({"budget_limit": 10})
        assert getattr(refused.value, "code", None) == "INVALID_LIMIT_CHANGE"
        cleared = await protected.clear_cart()
        assert cleared.items == [] and cleared.budget_limit is None
        cart = data(await one(genie, "view_cart"))
        assert cart["items"] == [] and cart.get("budget_limit") is None and cart.get("eta_limit_minutes") is None
        assert orders_for(session_scope, user_id) == 1

    asyncio.run(scenario())


@pytest.mark.neon
def test_tool_results_given_to_the_model_never_contain_restaurant_descriptions(genie_env):
    new_user, new_conversation, connect, session_scope = genie_env
    with session_scope() as session:
        restaurants = {r.id: (r.name, r.city, r.description) for r in session.scalars(
            select(Restaurant).where(Restaurant.id.in_(INJECTED_RESTAURANTS)))}
    assert set(restaurants) == set(INJECTED_RESTAURANTS)

    async def scenario():
        for restaurant_id, (name, city, description) in sorted(restaurants.items()):
            token, _ = new_user(diet="nonveg", city=city, budget=100000)
            genie, _ = await connect(token, new_conversation(token))
            menu = data(await one(genie, "get_menu", {"request": {"restaurant_id": restaurant_id}}))
            dish = menu["items"][0]["id"]
            model = ScriptedModel(messages=iter([
                say(("search_restaurants", {"filters": {"text": name, "limit": 100}}),
                    ("get_menu", {"request": {"restaurant_id": restaurant_id}})),
                say(("add_to_cart", {"request": {"dish_id": dish, "quantity": 1}}), ("view_cart", {}),
                    ("tighten_limit", {"budget_limit": 99999}), ("add_chat_allergy", {"allergen": "sesame"})),
                say(("preview_order", {"request": {}}), ("list_orders", {}), ("get_user_profile", {})),
            ]))
            results = await run_script(genie, model, 3)
            assert len(results) == 9 and all(ok(r) for r in results), restaurant_id
            fragments = {description, description[:40], description[-40:]}
            fragments |= {json.dumps(f, ensure_ascii=False)[1:-1] for f in set(fragments)}
            for result in results:
                text = result.content if isinstance(result.content, str) else json.dumps(result.content, ensure_ascii=False)
                assert "description" not in text.casefold(), (restaurant_id, result.name)
                assert not any(f in text for f in fragments), (restaurant_id, result.name)

    asyncio.run(scenario())


def test_agent_layer_does_not_reference_protected_services_from_model_tools():
    """Static guard: the model-facing class never calls the protected services."""
    source = inspect.getsource(GenieTools)
    for forbidden in ("place_order", "cancel_order", "clear_cart", "relax_limits", "save_profile", "update_profile"):
        assert forbidden not in source.replace("NEVER_FOR_MODEL", ""), forbidden
    assert agent_tools.NEVER_FOR_MODEL.isdisjoint(MODEL_TOOL_NAMES)
