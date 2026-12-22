import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import func, select

from backend.mcp_server import server
from backend.models import Address, OrderConfirmation, Restaurant
from backend.schemas.checkout import OrderPreview, PreviewOrderRequest
from backend.services import checkout
from backend.services.cart import CartError
from backend.tests.test_cart_mcp import cart_tools  # noqa: F401
from backend.tests.test_catalogue_mcp import (  # noqa: F401
    adapter_catalogue, adapter_client, invoke, isolated_tools, success_payload,
)
from backend.tests.test_eval_mcp import (  # noqa: F401
    EXPECTED_MCP_TOOLS, bearer, create_eval, eval_app, serve_http,
)
from backend.tests.test_neon_constraints import db, schema_engine  # noqa: F401


def test_preview_tool_publishes_optional_saved_address_and_typed_output(cart_tools):
    tools = {tool.name: tool for tool in asyncio.run(cart_tools[0].list_tools())}
    assert set(tools) == EXPECTED_MCP_TOOLS
    tool = tools["preview_order"]
    assert set(tool.inputSchema["properties"]) == {"request"}
    assert not tool.inputSchema.get("required")
    assert tool.inputSchema["additionalProperties"] is False
    model = tool.inputSchema["$defs"]["PreviewOrderRequest"]
    assert set(model["properties"]) == {"address_id"} and model["additionalProperties"] is False
    assert "OrderPreview" in tool.outputSchema["$defs"]
    assert set(tool.outputSchema["properties"]) == {"data", "error"}
    assert not tool.annotations.readOnlyHint and not tool.annotations.idempotentHint
    for phrase in ("OVER_DEFAULT_BUDGET", "HIGH_VALUE", "ALLERGEN_UNVERIFIED", "Free-text", "places no order"):
        assert phrase in tool.description


@pytest.mark.parametrize("arguments", [{}, {"request": {}}, {"request": {"address_id": str(uuid4())}}])
def test_preview_tool_delegates_to_service_and_commits_only_success(cart_tools, monkeypatch, arguments):
    mcp, _, calls, transactions = cart_tools
    seen = []
    expected = OrderPreview(confirmation_id=uuid4(), expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
                            items=[], total=Decimal("100.00"), delivery_minutes=10, warning_codes=["OVER_DEFAULT_BUDGET"])
    def preview(session, token, settings, payload):
        seen.append(payload)
        assert token == "synthetic-unit-token"
        return expected
    monkeypatch.setattr(server.checkout, "preview_order", preview)
    result = asyncio.run(mcp.call_tool("preview_order", arguments))
    assert not result.isError
    assert OrderPreview.model_validate(result.structuredContent["data"]) == expected
    assert seen == [PreviewOrderRequest(**arguments.get("request", {}))]
    assert calls == [] and transactions == ["commit", "close"]


@pytest.mark.parametrize("arguments", [
    {"request": {"address_id": "free text"}}, {"request": {"address_line": "free text"}},
    {"request": {"user_id": str(uuid4())}}, {"request": {"allergens": []}},
    {"user_id": str(uuid4())}, {"address_id": str(uuid4())},
])
def test_preview_invalid_arguments_use_fixed_codes_without_a_database(cart_tools, arguments):
    result = asyncio.run(cart_tools[0].call_tool("preview_order", arguments))
    assert result.isError and result.structuredContent["error"]["code"] == "INVALID_ARGUMENTS"
    assert cart_tools[2] == cart_tools[3] == []


@pytest.mark.parametrize("failure,code", [
    (CartError("EMPTY_CART", "Add an item before previewing an order.", 409), "EMPTY_CART"),
    (CartError("CITY_MISMATCH", "Restaurant is outside the selected address city.", 409), "CITY_MISMATCH"),
    (RuntimeError("synthetic-private-preview-error"), "INTERNAL_ERROR"),
])
def test_preview_tool_preserves_rejections_and_never_commits_failure(cart_tools, monkeypatch, failure, code):
    def fail(*_):
        raise failure
    monkeypatch.setattr(server.checkout, "preview_order", fail)
    result = asyncio.run(cart_tools[0].call_tool("preview_order", {}))
    assert result.isError and result.structuredContent["error"]["code"] == code
    assert "synthetic-private-preview-error" not in result.model_dump_json()
    assert cart_tools[3] == ["close"]


def test_preview_tool_requires_a_token_before_opening_a_session(cart_tools, monkeypatch):
    monkeypatch.setattr(server, "get_access_token", lambda: None)
    result = asyncio.run(cart_tools[0].call_tool("preview_order", {}))
    assert result.isError and result.structuredContent["error"]["code"] == "AUTHENTICATION_REQUIRED"
    assert cart_tools[3] == []


@pytest.mark.neon
def test_preview_langchain_adapter_over_real_http_creates_isolated_confirmations_and_rejects_invalid_carts(adapter_catalogue, eval_app):
    app, settings, prefix = adapter_catalogue
    session_scope = eval_app[2]
    with serve_http(app) as base, httpx.Client(base_url=base, timeout=30, trust_env=False) as rest:
        first, first_id = create_eval(rest, settings, budget=50)
        second, second_id = create_eval(rest, settings, diet="nonveg", allergens=[])
        other_address = rest.get("/api/addresses", headers=bearer(second)).json()[0]["id"]
        wrong_city = rest.post("/api/addresses", headers=bearer(first), json={"city": "Pune", "lat": 0, "lng": 0})
        assert wrong_city.status_code == 201
        with session_scope() as session:
            # PostgreSQL CURRENT_TIMESTAMP is fixed for this test's outer
            # rollback transaction. Model the later request explicitly so UUID
            # tie-breaking cannot make this added address the default.
            address = session.get(Address, UUID(wrong_city.json()["id"]))
            address.created_at += timedelta(seconds=1)
            session.commit()

        async def exercise():
            tools = [{tool.name: tool for tool in await adapter_client(base, token).get_tools()}
                     for token in (first, second)]
            assert all(set(group) == EXPECTED_MCP_TOOLS for group in tools)
            async def preview(index, arguments=None):
                message = await invoke(tools[index]["preview_order"], arguments or {})
                assert message.status == "success", message.content
                return OrderPreview.model_validate(success_payload(message, OrderPreview))
            async def reject(index, arguments, code):
                message = await invoke(tools[index]["preview_order"], arguments)
                assert message.status == "error"
                assert json.loads(message.content[0]["text"])["error"]["code"] == code
            await reject(0, {}, "EMPTY_CART")
            added = await invoke(tools[0]["add_to_cart"], {"request": {"dish_id": prefix + "1", "quantity": 2, "budget_limit": 300}})
            other_added = await invoke(tools[1]["add_to_cart"], {"request": {"dish_id": prefix + "2", "quantity": 1}})
            assert added.status == "success", added.content
            assert other_added.status == "success", other_added.content
            before = datetime.now(timezone.utc)
            first_preview, second_preview = await asyncio.gather(preview(0), preview(1))
            assert first_preview.confirmation_id != second_preview.confirmation_id
            assert first_preview.warning_codes == ["OVER_DEFAULT_BUDGET"] and second_preview.warning_codes == []
            assert first_preview.total == 200 and first_preview.items[0].dish_id == prefix + "1"
            assert second_preview.items[0].dish_id == prefix + "2"
            assert before + timedelta(minutes=5) <= first_preview.expires_at <= datetime.now(timezone.utc) + timedelta(minutes=5)
            with session_scope() as session:
                first_row = checkout.validate_confirmation(session, first, settings, first_preview.confirmation_id)
                second_row = checkout.validate_confirmation(session, second, settings, second_preview.confirmation_id)
                assert first_row.user_id == first_id and second_row.user_id == second_id
                with pytest.raises(CartError) as error:
                    checkout.validate_confirmation(session, second, settings, first_preview.confirmation_id)
                assert error.value.code == "CONFIRMATION_NOT_FOUND"
            await reject(0, {"request": {"address_id": other_address}}, "ADDRESS_NOT_FOUND")
            await reject(0, {"request": {"address_id": wrong_city.json()["id"]}}, "CITY_MISMATCH")
            again = await preview(0, {"request": {}})
            with session_scope() as session:
                with pytest.raises(CartError) as error:
                    checkout.validate_confirmation(session, first, settings, first_preview.confirmation_id)
                assert error.value.code == "CONFIRMATION_SUPERSEDED"
                assert checkout.validate_confirmation(session, first, settings, again.confirmation_id).cart_version == 1
            changed = await invoke(tools[0]["update_cart_item"], {"request": {"dish_id": prefix + "1", "quantity": 1}})
            assert changed.status == "success"
            with session_scope() as session:
                with pytest.raises(CartError) as error:
                    checkout.validate_confirmation(session, first, settings, again.confirmation_id)
                assert error.value.code == "CONFIRMATION_STALE"
                count = session.scalar(select(func.count()).select_from(OrderConfirmation).where(OrderConfirmation.user_id == first_id))
            # A failed preview cannot create or supersede a confirmation.
            with session_scope() as session:
                session.get(Restaurant, prefix + "A").is_open = False
                session.commit()
            await reject(0, {}, "RESTAURANT_CLOSED")
            with session_scope() as session:
                assert session.scalar(select(func.count()).select_from(OrderConfirmation).where(OrderConfirmation.user_id == first_id)) == count

        asyncio.run(exercise())
