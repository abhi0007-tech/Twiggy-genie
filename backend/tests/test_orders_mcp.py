import asyncio
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace
from uuid import UUID, uuid4

from fastapi import HTTPException
import httpx
import pytest

from backend.api import orders as events_api
from backend.mcp_server import server
from backend.models import Order
from backend.schemas.checkout import OrderPlaced, OrderPreview
from backend.schemas.orders import OrderRead, OrderRequest, OrdersRead
from backend.services import orders as order_service
from backend.services.orders import OrderError
from backend.tests.test_catalogue_mcp import (  # noqa: F401
    adapter_catalogue, adapter_client, invoke, isolated_tools, success_payload,
)
from backend.tests.test_eval_mcp import (  # noqa: F401
    EXPECTED_MCP_TOOLS, bearer, create_eval, eval_app, serve_http,
)
from backend.tests.test_neon_constraints import db, schema_engine  # noqa: F401


@pytest.fixture
def order_tools(isolated_tools, monkeypatch):
    mcp, settings, _ = isolated_tools
    calls, transactions = [], []
    session = SimpleNamespace(commit=lambda: transactions.append("commit"))
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    result = OrderRead(order_id=uuid4(), restaurant_id="R001", restaurant_name="Synthetic",
        placed_at=now, total=100, status="PLACED", estimated_delivery_at=now + timedelta(seconds=150), history=[])
    def operation(name):
        def run(*args):
            calls.append((name, args))
            return OrdersRead(orders=[result]) if name == "list_orders" else result
        return run
    service = SimpleNamespace(**{name: operation(name) for name in ("track_order", "cancel_order", "list_orders")})
    @contextmanager
    def sessions():
        try:
            yield session
        finally:
            transactions.append("close")
    def construct(actual_session, token, actual_settings):
        assert actual_session is session and actual_settings is settings and token == "synthetic-unit-token"
        return service
    monkeypatch.setattr(server, "get_session_factory", lambda: sessions)
    monkeypatch.setattr(server, "OrderService", construct)
    return mcp, service, calls, transactions


def test_order_schemas_descriptions_and_annotations(order_tools):
    tools = {tool.name: tool for tool in asyncio.run(order_tools[0].list_tools())}
    assert set(tools) == EXPECTED_MCP_TOOLS
    for name in ("track_order", "cancel_order", "list_orders"):
        tool = tools[name]
        assert tool.inputSchema["additionalProperties"] is False
        assert set(tool.inputSchema["properties"]) == (set() if name == "list_orders" else {"request"})
        assert ("OrdersRead" if name == "list_orders" else "OrderRead") in tool.outputSchema["$defs"]
        assert tool.annotations.idempotentHint
        assert tool.annotations.readOnlyHint == (name != "cancel_order")
        if name != "list_orders":
            assert tool.inputSchema["$defs"]["OrderRequest"]["additionalProperties"] is False
    assert "trusted button-approval" in tools["cancel_order"].description


@pytest.mark.parametrize("name", ["track_order", "cancel_order", "list_orders"])
def test_order_tools_delegate_and_commit_even_read_catchup(order_tools, name):
    mcp, _, calls, transactions = order_tools
    payload = {} if name == "list_orders" else {"request": {"order_id": str(uuid4())}}
    result = asyncio.run(mcp.call_tool(name, payload))
    assert not result.isError and len(calls) == 1 and calls[0][0] == name
    assert calls[0][1] == (() if name == "list_orders" else (OrderRequest(**payload["request"]),))
    assert transactions == ["commit", "close"]


@pytest.mark.parametrize("name", ["track_order", "cancel_order", "list_orders"])
def test_order_tools_require_authentication(order_tools, monkeypatch, name):
    monkeypatch.setattr(server, "get_access_token", lambda: None)
    arguments = {} if name == "list_orders" else {"request": {"order_id": str(uuid4())}}
    result = asyncio.run(order_tools[0].call_tool(name, arguments))
    assert result.isError and result.structuredContent["error"]["code"] == "AUTHENTICATION_REQUIRED"
    assert order_tools[2] == order_tools[3] == []


@pytest.mark.parametrize("name,arguments", [("list_orders", {"user_id": str(uuid4())}),
    ("list_orders", {"request": {}}), ("track_order", {}), ("cancel_order", {}),
    ("track_order", {"request": {"order_id": "invalid"}}),
    ("track_order", {"request": {"order_id": str(uuid4()), "user_id": str(uuid4())}}),
    ("cancel_order", {"request": {"order_id": str(uuid4()), "approved": True}}),
    ("cancel_order", {"request": {"order_id": str(uuid4())}, "approved": True})])
def test_invalid_order_tool_arguments_never_open_a_session(order_tools, name, arguments):
    result = asyncio.run(order_tools[0].call_tool(name, arguments))
    assert result.isError and result.structuredContent["error"]["code"] == "INVALID_ARGUMENTS"
    assert order_tools[2] == order_tools[3] == []


@pytest.mark.parametrize("failure,code", [(OrderError("ORDER_NOT_FOUND", "Order not found.", 404), "ORDER_NOT_FOUND"),
    (OrderError("ORDER_NOT_CANCELLABLE", "Cannot cancel.", 409), "ORDER_NOT_CANCELLABLE"),
    (HTTPException(401), "AUTHENTICATION_REQUIRED"), (RuntimeError("synthetic-private-error"), "INTERNAL_ERROR")])
def test_order_tool_errors_preserve_codes_never_commit_or_echo_details(order_tools, monkeypatch, failure, code):
    def fail(*_):
        raise failure
    monkeypatch.setattr(order_tools[1], "cancel_order", fail)
    result = asyncio.run(order_tools[0].call_tool("cancel_order", {"request": {"order_id": str(uuid4())}}))
    assert result.isError and result.structuredContent["error"]["code"] == code
    assert "synthetic-private-error" not in result.model_dump_json()
    assert order_tools[3] == ["close"]


async def tools_for(base, token):
    tools = {tool.name: tool for tool in await adapter_client(base, token).get_tools()}
    assert set(tools) == EXPECTED_MCP_TOOLS
    return tools


async def create_order(tools, prefix):
    assert (await invoke(tools["add_to_cart"], {"request": {"dish_id": prefix + "1", "quantity": 1}})).status == "success"
    preview = success_payload(await invoke(tools["preview_order"], {}), OrderPreview)
    return success_payload(await invoke(tools["place_order"], {"request": {
        "confirmation_id": preview["confirmation_id"], "acknowledged_warnings": preview["warning_codes"]}}), OrderPlaced)


def error_code(message):
    assert message.status == "error"
    return json.loads(message.content[0]["text"])["error"]["code"]


@pytest.mark.neon
def test_order_tools_over_real_http_isolation_cancellation_and_concurrent_tracking(adapter_catalogue, eval_app, monkeypatch):
    app, settings, prefix = adapter_catalogue
    session_scope = eval_app[2]
    clock = SimpleNamespace(now=datetime.now(timezone.utc))
    monkeypatch.setattr(order_service, "utc_now", lambda: clock.now)
    with serve_http(app) as base, httpx.Client(base_url=base, timeout=30, trust_env=False) as rest:
        first, _ = create_eval(rest, settings, allergens=[])
        second, _ = create_eval(rest, settings, allergens=[])
        async def exercise():
            tools = [await tools_for(base, token) for token in (first, second)]
            placed = [await create_order(group, prefix) for group in tools]
            with session_scope() as session:
                starts = [session.get(Order, UUID(row["order_id"])).created_at for row in placed]
            async def call(index, name, identifier=None):
                return await invoke(tools[index][name], {} if identifier is None else {"request": {"order_id": identifier}})
            for name in ("track_order", "cancel_order"):
                assert error_code(await call(1, name, placed[0]["order_id"])) == "ORDER_NOT_FOUND"
                assert error_code(await call(0, name, str(uuid4()))) == "ORDER_NOT_FOUND"
            own = success_payload(await call(0, "list_orders"), OrdersRead)
            assert [row["order_id"] for row in own["orders"]] == [placed[0]["order_id"]]
            clock.now = starts[0] + timedelta(seconds=15)
            cancelled = success_payload(await call(0, "cancel_order", placed[0]["order_id"]), OrderRead)
            assert cancelled["status"] == "CANCELLED"
            assert success_payload(await call(0, "cancel_order", placed[0]["order_id"]), OrderRead) == cancelled
            clock.now = starts[1] + timedelta(seconds=35)
            assert error_code(await call(1, "cancel_order", placed[1]["order_id"])) == "ORDER_NOT_CANCELLABLE"
            clock.now = starts[1] + timedelta(seconds=150)
            results = await asyncio.gather(*(call(1, "track_order", placed[1]["order_id"]) for _ in range(3)))
            tracked = [success_payload(row, OrderRead) for row in results]
            assert all(row == tracked[0] for row in tracked)
            assert tracked[0]["status"] == "DELIVERED" and len(tracked[0]["history"]) == 5
            assert success_payload(await call(0, "track_order", placed[0]["order_id"]), OrderRead) == cancelled
        asyncio.run(exercise())


@pytest.mark.neon
def test_sse_over_real_http_auth_isolation_timeline_replay_and_terminal_close(adapter_catalogue, eval_app, monkeypatch):
    app, settings, prefix = adapter_catalogue
    session_scope = eval_app[2]
    monkeypatch.setattr(events_api, "get_session_factory", lambda: session_scope)
    monkeypatch.setattr(events_api, "POLL_SECONDS", 0)
    with serve_http(app) as base, httpx.Client(base_url=base, timeout=30, trust_env=False) as rest:
        first, _ = create_eval(rest, settings, allergens=[])
        second, _ = create_eval(rest, settings, allergens=[])
        async def setup():
            tools = await tools_for(base, first)
            return await create_order(tools, prefix), await create_order(tools, prefix)
        placed, cancelled = asyncio.run(setup())
        path = f"/api/orders/{placed['order_id']}/events"
        for headers in ({}, bearer("synthetic-invalid-token")):
            assert rest.get(path, headers=headers).status_code == 401
        assert rest.get(path, headers=bearer(second)).status_code == 404
        assert rest.get(f"/api/orders/{uuid4()}/events", headers=bearer(first)).status_code == 404
        assert rest.get("/api/orders/invalid/events", headers=bearer(first)).status_code == 422
        with session_scope() as session:
            start = session.get(Order, UUID(placed["order_id"])).created_at
            cancel_start = session.get(Order, UUID(cancelled["order_id"])).created_at
        moments = iter(start + timedelta(seconds=seconds) for seconds in (0, 15, 35, 90, 150))
        monkeypatch.setattr(order_service, "utc_now", lambda: next(moments))
        with rest.stream("GET", path, headers=bearer(first)) as response:
            assert response.status_code == 200 and response.headers["content-type"].startswith("text/event-stream")
            assert response.headers["cache-control"] == "no-cache"
            lines = list(response.iter_lines())
        payloads = [json.loads(line.removeprefix("data: ")) for line in lines if line.startswith("data: ")]
        assert [row["status"] for row in payloads] == ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
        assert len({row["id"] for row in payloads}) == 5
        assert all(row["order_id"] == placed["order_id"] for row in payloads)
        monkeypatch.setattr(order_service, "utc_now", lambda: start + timedelta(days=1))
        replay = rest.get(path, headers=bearer(first))
        assert [json.loads(line[6:]) for line in replay.text.splitlines() if line.startswith("data: ")] == payloads
        # Simulate an approved application cancellation between stream polls.
        actual_read = events_api.read_order
        clock = SimpleNamespace(now=cancel_start)
        monkeypatch.setattr(order_service, "utc_now", lambda: clock.now)
        polls = []
        def read_with_cancellation(token, actual_settings, identifier):
            polls.append(identifier)
            if len(polls) == 2:
                clock.now = cancel_start + timedelta(seconds=15)
                with session_scope() as session:
                    order_service.OrderService(session, token, actual_settings).cancel_order({"order_id": identifier})
                    session.commit()
            return actual_read(token, actual_settings, identifier)
        monkeypatch.setattr(events_api, "read_order", read_with_cancellation)
        cancel_path = f"/api/orders/{cancelled['order_id']}/events"
        terminal = rest.get(cancel_path, headers=bearer(first))
        assert terminal.status_code == 200
        assert len(polls) == 2
        assert [json.loads(line[6:])["status"] for line in terminal.text.splitlines() if line.startswith("data: ")] == ["PLACED", "ACCEPTED", "CANCELLED"]
        replay_cancelled = rest.get(cancel_path, headers=bearer(first))
        assert [line for line in replay_cancelled.text.splitlines() if line.startswith("data: ")] == [
            line for line in terminal.text.splitlines() if line.startswith("data: ")]
