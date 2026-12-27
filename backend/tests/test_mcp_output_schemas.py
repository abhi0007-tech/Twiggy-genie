"""Every MCP tool's real structured result must match the outputSchema it publishes.

Real HTTP (uvicorn) and the MCP SDK client, one fresh eval user, no LLM. Everything written
runs inside the `db` fixture's outer transaction and is rolled back; no data is deleted.
Run with: python -m pytest backend/tests/test_mcp_output_schemas.py --run-neon
"""
import asyncio

import httpx
from jsonschema import Draft202012Validator
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import pytest

from backend.tests.test_eval_mcp import (  # noqa: F401
    EXPECTED_MCP_TOOLS, bearer, create_eval, eval_app, serve_http,
)


pytestmark = pytest.mark.neon

PROFILE = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
HOME = "R007"  # Open Bengaluru restaurant from the dataset, as in test_e2e_mcp.


def test_every_tool_result_matches_its_published_output_schema(eval_app):
    app, settings, _ = eval_app

    async def scenario(base, token):
        async with httpx.AsyncClient(headers=bearer(token), timeout=30, trust_env=False) as client, \
                streamable_http_client(base + "/mcp", http_client=client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = {tool.name: tool for tool in (await session.list_tools()).tools}
                assert set(tools) == EXPECTED_MCP_TOOLS
                checked = {}

                async def call(name, payload=None, *, success=True):
                    argument = "filters" if name == "search_restaurants" else "request"
                    result = await session.call_tool(name, {} if payload is None else {argument: payload})
                    assert result.isError is not success, (name, result.structuredContent)
                    assert result.structuredContent is not None, name
                    errors = sorted(Draft202012Validator(tools[name].outputSchema).iter_errors(
                        result.structuredContent), key=str)
                    assert not errors, (name, [f"{list(e.absolute_path)}: {e.message}" for e in errors])
                    checked[name] = result.structuredContent
                    return result.structuredContent.get("data")

                await call("get_user_profile")
                await call("search_restaurants", {"limit": 20})
                menu = await call("get_menu", {"restaurant_id": HOME})
                dishes = [item["id"] for item in menu["items"]
                          if item["safety"]["status"] == "eligible" and float(item["price"]) <= 250]
                assert len(dishes) >= 2, "The dataset menu needs two eligible dishes for this check."
                first, second = dishes[:2]

                await call("add_to_cart", {"dish_id": first, "quantity": 1})
                await call("view_cart")
                await call("update_cart_item", {"dish_id": first, "quantity": 2})
                await call("replace_cart_item", {"dish_id": first, "replacement_dish_id": second})
                await call("add_to_cart", {"dish_id": first, "quantity": 1})
                await call("remove_from_cart", {"dish_id": first})
                await call("update_cart_constraints", {"budget_limit": 500, "eta_limit_minutes": 120})
                # clear_cart has no success path over MCP by design: it always asks for the app.
                await call("clear_cart", success=False)
                assert checked["clear_cart"]["error"]["code"] == "APPROVAL_REQUIRED"

                preview = await call("preview_order")
                placed = await call("place_order", {"confirmation_id": preview["confirmation_id"],
                                                    "acknowledged_warnings": preview["warning_codes"]})
                await call("track_order", {"order_id": placed["order_id"]})
                await call("list_orders")
                await call("cancel_order", {"order_id": placed["order_id"]})
                assert set(checked) == EXPECTED_MCP_TOOLS

    with serve_http(app) as base, httpx.Client(base_url=base, timeout=30, trust_env=False) as rest:
        token, _ = create_eval(rest, settings, **PROFILE)
        asyncio.run(scenario(base, token))
