import asyncio
from contextlib import contextmanager
from decimal import Decimal
import json
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from backend.mcp_server import server
from backend.models import Dish, Restaurant
from backend.schemas.cart import CartRead
from backend.services.cart import CartError
from backend.tests.test_catalogue_mcp import (  # noqa: F401
    adapter_catalogue, adapter_client, invoke, isolated_tools, success_payload,
)
from backend.tests.test_eval_mcp import (  # noqa: F401
    EXPECTED_MCP_TOOLS, create_eval, eval_app, serve_http,
)


@pytest.fixture
def cart_tools(isolated_tools, monkeypatch):
    mcp, settings, _ = isolated_tools
    calls, transactions = [], []
    session = SimpleNamespace(commit=lambda: transactions.append("commit"))

    @contextmanager
    def session_scope():
        try:
            yield session
        finally:
            transactions.append("close")

    def operation(name):
        def execute(*args):
            calls.append((name, args))
            return CartRead(version=1, budget_limit=Decimal("300.00"), budget_source="request", budget_strict=True)
        return execute

    service = SimpleNamespace(**{name: operation(name) for name in (
        "view_cart", "add_item", "update_item", "remove_item", "replace_item", "update_constraints", "clear_cart",
    )})

    def create_service(actual_session, token, actual_settings):
        assert actual_session is session and token == "synthetic-unit-token" and actual_settings is settings
        return service

    monkeypatch.setattr(server, "get_session_factory", lambda: session_scope)
    monkeypatch.setattr(server, "CartService", create_service)
    return mcp, service, calls, transactions


def test_cart_tool_schemas_names_and_descriptions_are_typed(cart_tools):
    tools = {tool.name: tool for tool in asyncio.run(cart_tools[0].list_tools())}
    assert set(tools) == EXPECTED_MCP_TOOLS
    for name, model in server.CART_INPUTS.items():
        tool = tools[name]
        assert tool.inputSchema["additionalProperties"] is False
        assert set(tool.inputSchema["properties"]) == ({"request"} if model else set())
        if model:
            assert tool.inputSchema["$defs"][model.__name__]["additionalProperties"] is False
        assert set(tool.outputSchema["properties"]) == {"data", "error"}
        assert "CartRead" in tool.outputSchema["$defs"]
        assert tool.description
        assert tool.annotations.readOnlyHint == (name in {"view_cart", "clear_cart"})
    assert "Twiggy app" in tools["clear_cart"].description and "Confirm" in tools["clear_cart"].description
    assert "APPROVAL_REQUIRED" in tools["clear_cart"].description


@pytest.mark.parametrize("name,method,payload", [
    ("view_cart", "view_cart", None),
    ("add_to_cart", "add_item", {"dish_id": "D0001", "quantity": 1, "budget_limit": 300}),
    ("update_cart_item", "update_item", {"dish_id": "D0001", "quantity": 2}),
    ("remove_from_cart", "remove_item", {"dish_id": "D0001"}),
    ("replace_cart_item", "replace_item", {"dish_id": "D0001", "replacement_dish_id": "D0002"}),
    ("update_cart_constraints", "update_constraints", {"budget_limit": 300, "eta_limit_minutes": 30}),
])
def test_cart_tools_only_delegate_to_shared_service_and_commit_successful_writes(cart_tools, name, method, payload):
    mcp, _, calls, transactions = cart_tools
    result = asyncio.run(mcp.call_tool(name, {"request": payload} if payload is not None else {}))
    assert not result.isError and result.structuredContent["data"]["version"] == 1
    assert len(calls) == 1 and calls[0][0] == method
    assert calls[0][1] == (() if payload is None else (server.CART_INPUTS[name](**payload),))
    assert transactions == (["close"] if payload is None else ["commit", "close"])


def test_clear_cannot_dispatch_to_real_service_or_open_a_session(cart_tools):
    mcp, _, calls, transactions = cart_tools
    result = asyncio.run(mcp.call_tool("clear_cart", {}))
    assert result.isError and result.structuredContent["error"]["code"] == "APPROVAL_REQUIRED"
    assert "Twiggy app" in result.structuredContent["error"]["message"]
    assert calls == transactions == []


@pytest.mark.parametrize("name", server.CART_INPUTS)
def test_no_cart_tool_accepts_top_level_identity_or_approval_arguments(cart_tools, name):
    result = asyncio.run(cart_tools[0].call_tool(name, {"user_id": str(uuid4()), "approved": True}))
    assert result.isError and result.structuredContent["error"]["code"] == "INVALID_ARGUMENTS"
    assert cart_tools[2] == cart_tools[3] == []


@pytest.mark.parametrize("arguments,code", [
    ({}, "INVALID_ARGUMENTS"),
    ({"request": {"dish_id": "D0001", "quantity": 0}}, "INVALID_QUANTITY"),
    ({"request": {"dish_id": "D0001", "quantity": True}}, "INVALID_QUANTITY"),
    ({"request": {"dish_id": "D0001", "quantity": 1.5}}, "INVALID_QUANTITY"),
    ({"request": {"dish_id": "D0001", "quantity": 1, "user_id": str(uuid4())}}, "INVALID_ARGUMENTS"),
    ({"request": {"dish_id": "D0001", "quantity": 1, "conversation_id": str(uuid4())}}, "INVALID_ARGUMENTS"),
])
def test_cart_input_rejections_have_fixed_codes_without_service_calls(cart_tools, arguments, code):
    result = asyncio.run(cart_tools[0].call_tool("add_to_cart", arguments))
    assert result.isError and result.structuredContent["error"]["code"] == code
    assert cart_tools[2] == cart_tools[3] == []


@pytest.mark.parametrize("name,payload", [("view_cart", {}), ("clear_cart", {}),
    ("add_to_cart", {"request": {"dish_id": "D0001", "quantity": 1}})])
def test_cart_tools_require_authentication(cart_tools, monkeypatch, name, payload):
    monkeypatch.setattr(server, "get_access_token", lambda: None)
    result = asyncio.run(cart_tools[0].call_tool(name, payload))
    assert result.isError and result.structuredContent["error"]["code"] == "AUTHENTICATION_REQUIRED"
    assert cart_tools[2] == cart_tools[3] == []


@pytest.mark.parametrize("failure,code", [
    (CartError("ALLERGEN_VIOLATION", "A cart dish conflicts with your allergies.", 409), "ALLERGEN_VIOLATION"),
    (RuntimeError("synthetic-private-error-detail"), "INTERNAL_ERROR"),
])
def test_cart_failures_preserve_codes_suppress_internal_details_and_never_commit(cart_tools, failure, code):
    mcp, service, _, transactions = cart_tools
    def fail(_request):
        raise failure
    service.add_item = fail
    result = asyncio.run(mcp.call_tool("add_to_cart", {"request": {"dish_id": "D0001", "quantity": 1}}))
    assert result.isError and result.structuredContent["error"]["code"] == code
    assert "synthetic-private-error-detail" not in result.model_dump_json()
    assert transactions == ["close"]


@pytest.mark.neon
def test_cart_adapter_over_real_http_preserves_limits_approvals_and_user_isolation(adapter_catalogue, eval_app):
    # The shared fixture commits only savepoints on a test-owned outer transaction.
    # All eval users, catalogue rows and cart writes are rolled back on teardown.
    app, settings, prefix = adapter_catalogue
    with eval_app[2]() as session:
        session.add(Restaurant(id=prefix + "C", name="Synthetic second restaurant", city="Bengaluru",
                               cuisine="Indian", description="SYNTHETIC_DESCRIPTION_DO_NOT_EXPOSE",
                               lat=0, lng=0, rating=4, open_hours="10:00-23:00", is_open=True, price_band=1))
        session.flush()
        session.add(Dish(id=prefix + "5", restaurant_id=prefix + "C", name="Other plain rice",
                         veg_type="veg", jain_friendly=True, allergens=[], spice_level=0,
                         price=100, prep_minutes=10, rating=4))
        session.commit()
    with serve_http(app) as base, httpx.Client(base_url=base, timeout=30, trust_env=False) as rest:
        first, first_id = create_eval(rest, settings, diet="veg", allergens=["peanut"])
        second, second_id = create_eval(rest, settings, diet="nonveg", allergens=[])
        assert first_id != second_id

        async def exercise():
            tools = [{tool.name: tool for tool in await adapter_client(base, token).get_tools()}
                     for token in (first, second)]
            assert all(set(group) == EXPECTED_MCP_TOOLS for group in tools)

            async def cart(index, name="view_cart", request=None):
                message = await invoke(tools[index][name], {} if request is None else {"request": request})
                # Compare typed money values: PostgreSQL returns Decimal('300.00')
                # while a command can return Decimal('300'). They are equal amounts.
                return CartRead.model_validate(success_payload(message, CartRead)).model_dump()

            async def reject(index, name, code, request=None):
                before = await cart(index)
                message = await invoke(tools[index][name], {} if request is None else {"request": request})
                assert message.status == "error"
                error = json.loads(message.content[0]["text"])["error"]
                assert error["code"] == code
                # Includes items, version, both limits, sources and warnings.
                assert await cart(index) == before

            assert (await cart(0))["items"] == (await cart(1))["items"] == []
            added = await cart(0, "add_to_cart", {"dish_id": prefix + "1", "quantity": 2,
                                                  "budget_limit": 300, "eta_limit_minutes": 100000})
            assert added["version"] == 1 and Decimal(added["total"]) == 200
            assert Decimal(added["items"][0]["line_total"]) == 200 and added["delivery_minutes"] > 10
            assert added["budget_strict"] and added["eta_source"] == "request"
            assert await cart(0) == added and (await cart(1))["items"] == []
            await reject(0, "add_to_cart", "RESTAURANT_MISMATCH", {"dish_id": prefix + "5", "quantity": 1})
            other = await cart(1, "add_to_cart", {"dish_id": prefix + "2", "quantity": 1})
            assert other["id"] != added["id"] and other["items"][0]["safety"]["status"] == "eligible"
            await reject(0, "add_to_cart", "ALLERGEN_VIOLATION", {"dish_id": prefix + "2", "quantity": 1})
            await reject(0, "add_to_cart", "DIET_VIOLATION", {"dish_id": prefix + "3", "quantity": 1})
            await reject(0, "add_to_cart", "BUDGET_EXCEEDED", {"dish_id": prefix + "1", "quantity": 2})
            await reject(0, "update_cart_constraints", "ETA_EXCEEDED", {"eta_limit_minutes": 1})
            await reject(0, "update_cart_constraints", "LIMIT_LOOSENING_NOT_ALLOWED", {"budget_limit": 301})
            await reject(0, "update_cart_constraints", "BUDGET_EXCEEDED", {"budget_limit": 199})
            await reject(0, "clear_cart", "APPROVAL_REQUIRED")
            await reject(1, "clear_cart", "APPROVAL_REQUIRED")
            assert await cart(1) == other
            # Direct HTTP bypasses the adapter's own input schema: approval flags
            # are still rejected by the server and cannot reach the real clear.
            for arguments in ({"approved": True}, {"confirmation_id": str(uuid4())}):
                with httpx.Client(timeout=30, trust_env=False) as raw:
                    response = raw.post(base + "/mcp", headers={
                        "Authorization": "Bearer " + first, "Accept": "application/json, text/event-stream",
                    }, json={"jsonrpc": "2.0", "id": 90, "method": "tools/call",
                             "params": {"name": "clear_cart", "arguments": arguments}})
                assert response.status_code == 200
                assert response.json()["result"]["structuredContent"]["error"]["code"] == "INVALID_ARGUMENTS"
                assert await cart(0) == added
            tightened = await cart(0, "update_cart_constraints", {"budget_limit": 250, "eta_limit_minutes": 99999})
            assert tightened["version"] == 2 and tightened["items"] == added["items"]
            changed = await cart(0, "update_cart_item", {"dish_id": prefix + "1", "quantity": 1})
            assert changed["version"] == 3 and Decimal(changed["total"]) == 100
            await reject(0, "replace_cart_item", "ALLERGEN_VIOLATION",
                         {"dish_id": prefix + "1", "replacement_dish_id": prefix + "2"})
            replaced = await cart(1, "replace_cart_item", {"dish_id": prefix + "2", "replacement_dish_id": prefix + "4"})
            assert replaced["version"] == 2 and replaced["items"][0]["dish_id"] == prefix + "4"
            empty = await cart(0, "remove_from_cart", {"dish_id": prefix + "1"})
            assert empty["version"] == 4 and empty["items"] == []
            for field in ("budget_limit", "budget_source", "budget_strict", "eta_limit_minutes", "eta_source"):
                assert empty[field] == tightened[field]
            await reject(0, "clear_cart", "APPROVAL_REQUIRED")
            switched = await cart(0, "add_to_cart", {"dish_id": prefix + "5", "quantity": 1})
            assert switched["restaurant_id"] == prefix + "C" and switched["version"] == 5
            for field in ("budget_limit", "budget_source", "budget_strict", "eta_limit_minutes", "eta_source"):
                assert switched[field] == empty[field]
            # Overlap writes for both bearer identities, then concurrent reads.
            await asyncio.gather(cart(0, "add_to_cart", {"dish_id": prefix + "5", "quantity": 1}),
                                 cart(1, "update_cart_item", {"dish_id": prefix + "4", "quantity": 2}))
            snapshots = await asyncio.gather(cart(0), cart(1))
            assert snapshots[0]["id"] != snapshots[1]["id"]
            assert snapshots[0]["items"][0]["dish_id"] == prefix + "5"
            assert snapshots[1]["items"][0]["dish_id"] == prefix + "4"
            results = await asyncio.gather(*(cart(index) for _ in range(3) for index in (0, 1)))
            assert results == snapshots * 3

        asyncio.run(exercise())


@pytest.mark.neon
def test_a_cart_line_holds_at_most_fifty_over_real_http(adapter_catalogue, eval_app):
    # Same rolled-back fixture as above: eval users and cart writes are undone on teardown.
    app, settings, prefix = adapter_catalogue
    with serve_http(app) as base, httpx.Client(base_url=base, timeout=30, trust_env=False) as rest:
        token, _ = create_eval(rest, settings, diet="veg", allergens=["peanut"])

        async def exercise():
            tools = {tool.name: tool for tool in await adapter_client(base, token).get_tools()}

            async def call(name, request):
                message = await invoke(tools[name], {"request": request})
                return message.status, json.loads(message.content[0]["text"])

            status, body = await call("add_to_cart", {"dish_id": prefix + "1", "quantity": 50})
            assert status != "error" and body["data"]["items"][0]["quantity"] == 50
            for name, request in (("add_to_cart", {"dish_id": prefix + "1", "quantity": 1}),
                                  ("update_cart_item", {"dish_id": prefix + "1", "quantity": 51}),
                                  ("update_cart_item", {"dish_id": prefix + "1", "quantity": 0}),
                                  ("update_cart_item", {"dish_id": prefix + "1", "quantity": -1})):
                status, body = await call(name, request)
                assert status == "error" and body["error"]["code"] == "INVALID_QUANTITY", (name, request)
            view = await invoke(tools["view_cart"], {})
            assert json.loads(view.content[0]["text"])["data"]["items"][0]["quantity"] == 50

        asyncio.run(exercise())
