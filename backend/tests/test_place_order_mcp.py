import asyncio
from decimal import Decimal
import json
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import func, select

from backend.mcp_server import server
from backend.models import Order, OrderConfirmation, OrderItem, OrderStatusHistory
from backend.schemas.checkout import OrderPlaced, OrderPreview, PlaceOrderRequest
from backend.services.cart import CartError
from backend.tests.test_cart_mcp import cart_tools  # noqa: F401
from backend.tests.test_catalogue_mcp import (  # noqa: F401
    adapter_catalogue, adapter_client, invoke, isolated_tools, success_payload,
)
from backend.tests.test_eval_mcp import (  # noqa: F401
    EXPECTED_MCP_TOOLS, create_eval, eval_app, serve_http,
)
from backend.tests.test_neon_constraints import db, schema_engine  # noqa: F401


def test_place_tool_has_required_typed_inputs_output_and_destructive_annotations(cart_tools):
    tools = {tool.name: tool for tool in asyncio.run(cart_tools[0].list_tools())}
    assert set(tools) == EXPECTED_MCP_TOOLS
    tool = tools["place_order"]
    assert tool.inputSchema["additionalProperties"] is False
    assert tool.inputSchema["required"] == ["request"]
    schema = tool.inputSchema["$defs"]["PlaceOrderRequest"]
    assert set(schema["required"]) == {"confirmation_id", "acknowledged_warnings"}
    assert schema["additionalProperties"] is False
    assert "OrderPlaced" in tool.outputSchema["$defs"]
    assert tool.annotations.destructiveHint and not tool.annotations.readOnlyHint
    assert not tool.annotations.idempotentHint
    assert "trusted approval" in tool.description and "WARNINGS_NOT_ACKNOWLEDGED" in tool.description


def test_place_tool_only_delegates_to_shared_service_and_commits_success(cart_tools, monkeypatch):
    mcp, _, calls, transactions = cart_tools
    payload = {"confirmation_id": str(uuid4()), "acknowledged_warnings": ["HIGH_VALUE"]}
    expected = OrderPlaced(order_id=uuid4(), status="PLACED", total=Decimal("2100.00"), delivery_minutes=20)
    seen = []
    def place(session, token, settings, request):
        assert token == "synthetic-unit-token"
        seen.append(request)
        return expected
    monkeypatch.setattr(server.checkout, "place_order", place)
    result = asyncio.run(mcp.call_tool("place_order", {"request": payload}))
    assert not result.isError and OrderPlaced.model_validate(result.structuredContent["data"]) == expected
    assert seen == [PlaceOrderRequest(**payload)]
    assert calls == [] and transactions == ["commit", "close"]


@pytest.mark.parametrize("arguments", [
    {}, {"request": {}}, {"request": {"acknowledged_warnings": []}},
    {"request": {"confirmation_id": "not-a-uuid", "acknowledged_warnings": []}},
    {"request": {"confirmation_id": str(uuid4())}},
    {"request": {"confirmation_id": str(uuid4()), "acknowledged_warnings": ["invented"]}},
    {"request": {"confirmation_id": str(uuid4()), "acknowledged_warnings": [], "user_id": str(uuid4())}},
    {"request": {"confirmation_id": str(uuid4()), "acknowledged_warnings": []}, "approved": True},
])
def test_invalid_place_inputs_never_open_a_database_session(cart_tools, arguments):
    result = asyncio.run(cart_tools[0].call_tool("place_order", arguments))
    assert result.isError and result.structuredContent["error"]["code"] == "INVALID_ARGUMENTS"
    assert cart_tools[2] == cart_tools[3] == []


@pytest.mark.parametrize("code", ["CONFIRMATION_NOT_FOUND", "CONFIRMATION_EXPIRED", "CONFIRMATION_USED",
    "CART_CHANGED", "WARNINGS_NOT_ACKNOWLEDGED", "BUDGET_EXCEEDED", "ALLERGEN_VIOLATION"])
def test_place_rejections_preserve_fixed_codes_and_never_commit(cart_tools, monkeypatch, code):
    def fail(*_):
        raise CartError(code, "Synthetic fixed rejection.", 409)
    monkeypatch.setattr(server.checkout, "place_order", fail)
    result = asyncio.run(cart_tools[0].call_tool("place_order", {
        "request": {"confirmation_id": str(uuid4()), "acknowledged_warnings": []}}))
    assert result.isError and result.structuredContent["error"]["code"] == code
    assert cart_tools[3] == ["close"]


def test_unexpected_place_failure_does_not_leak_details_or_commit(cart_tools, monkeypatch):
    def fail(*_):
        raise RuntimeError("synthetic-private-placement-error")
    monkeypatch.setattr(server.checkout, "place_order", fail)
    result = asyncio.run(cart_tools[0].call_tool("place_order", {
        "request": {"confirmation_id": str(uuid4()), "acknowledged_warnings": []}}))
    assert result.isError and result.structuredContent["error"]["code"] == "INTERNAL_ERROR"
    assert "synthetic-private-placement-error" not in result.model_dump_json()
    assert cart_tools[3] == ["close"]


def test_place_requires_authentication_before_opening_a_session(cart_tools, monkeypatch):
    monkeypatch.setattr(server, "get_access_token", lambda: None)
    result = asyncio.run(cart_tools[0].call_tool("place_order", {
        "request": {"confirmation_id": str(uuid4()), "acknowledged_warnings": []}}))
    assert result.isError and result.structuredContent["error"]["code"] == "AUTHENTICATION_REQUIRED"
    assert cart_tools[3] == []


@pytest.mark.neon
def test_place_over_real_http_acknowledges_warnings_and_double_submit_creates_one_order(adapter_catalogue, eval_app):
    # The fixture serializes DB sessions on its one outer rollback connection.
    # HTTP calls overlap, but this is not independent PostgreSQL transaction
    # contention. All eval users, confirmations and order writes roll back.
    app, settings, prefix = adapter_catalogue
    session_scope = eval_app[2]
    with serve_http(app) as base, httpx.Client(base_url=base, timeout=30, trust_env=False) as rest:
        first, first_id = create_eval(rest, settings, allergens=["sesame"], budget=500)
        second, second_id = create_eval(rest, settings, diet="nonveg", allergens=[])

        async def exercise():
            tools = [{tool.name: tool for tool in await adapter_client(base, token).get_tools()}
                     for token in (first, second)]
            assert all(set(group) == EXPECTED_MCP_TOOLS for group in tools)
            async def call(index, name, payload=None):
                return await invoke(tools[index][name], {} if payload is None else {"request": payload})
            def code(message):
                assert message.status == "error"
                return json.loads(message.content[0]["text"])["error"]["code"]
            assert code(await call(0, "place_order", {"confirmation_id": str(uuid4()), "acknowledged_warnings": []})) == "CONFIRMATION_NOT_FOUND"
            added = await call(0, "add_to_cart", {"dish_id": prefix + "1", "quantity": 21, "budget_limit": 3000})
            assert added.status == "success"
            other_added = await call(1, "add_to_cart", {"dish_id": prefix + "2", "quantity": 1})
            assert other_added.status == "success"
            before = success_payload(await call(0, "view_cart"), server.CartRead)
            other_before = success_payload(await call(1, "view_cart"), server.CartRead)
            preview = OrderPreview.model_validate(success_payload(await call(0, "preview_order"), OrderPreview))
            assert set(preview.warning_codes) == {"OVER_DEFAULT_BUDGET", "HIGH_VALUE", "ALLERGEN_UNVERIFIED"}
            request = {"confirmation_id": str(preview.confirmation_id), "acknowledged_warnings": preview.warning_codes}
            assert code(await call(1, "place_order", request)) == "CONFIRMATION_NOT_FOUND"
            for warning in preview.warning_codes:
                partial = {**request, "acknowledged_warnings": [c for c in preview.warning_codes if c != warning]}
                assert code(await call(0, "place_order", partial)) == "WARNINGS_NOT_ACKNOWLEDGED"
                assert success_payload(await call(0, "view_cart"), server.CartRead) == before
            # Start both HTTP invocations together with the same confirmation ID.
            barrier = asyncio.Barrier(2)
            async def submit():
                await barrier.wait()
                return await call(0, "place_order", request)
            results = await asyncio.gather(submit(), submit())
            successes = [m for m in results if m.status == "success"]
            failures = [m for m in results if m.status == "error"]
            assert len(successes) == len(failures) == 1 and code(failures[0]) == "CONFIRMATION_USED"
            placed = OrderPlaced.model_validate(success_payload(successes[0], OrderPlaced))
            assert placed.status == "PLACED" and placed.total == 2100 and placed.delivery_minutes == preview.delivery_minutes
            empty = success_payload(await call(0, "view_cart"), server.CartRead)
            assert empty["items"] == [] and empty["budget_limit"] is None and empty["eta_limit_minutes"] is None
            assert empty["version"] == before["version"] + 1
            assert success_payload(await call(1, "view_cart"), server.CartRead) == other_before
            with session_scope() as session:
                orders = session.scalars(select(Order).where(Order.confirmation_id == preview.confirmation_id)).all()
                assert len(orders) == 1 and orders[0].id == placed.order_id and orders[0].user_id == first_id
                assert session.scalar(select(func.count()).select_from(Order).where(Order.user_id == second_id)) == 0
                item = session.scalar(select(OrderItem).where(OrderItem.order_id == placed.order_id))
                assert item.dish_name == "Plain Rice" and item.quantity == 21 and item.unit_price == 100
                assert session.scalar(select(func.count()).select_from(OrderStatusHistory).where(
                    OrderStatusHistory.order_id == placed.order_id, OrderStatusHistory.status == "PLACED")) == 1
                assert session.get(OrderConfirmation, preview.confirmation_id).used_at is not None
            assert code(await call(0, "place_order", request)) == "CONFIRMATION_USED"
            assert UUID(empty["id"]) is not None

        asyncio.run(exercise())
