"""Check an existing deployment, including the whole MCP order flow.

Each run persists one new eval identity plus one cart, confirmation and order,
which the script cancels straight away (before the simulator reaches PREPARING).
Run from an installed backend environment: python scripts/smoke_live.py BASE_URL
No local settings or .env file are read. Tokens and response bodies are not logged.
"""

import argparse
import asyncio
from collections.abc import Callable
from datetime import timedelta
import logging
import sys
from urllib.parse import urlsplit

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


REQUIRED_TOOLS = {"search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order",
                  "place_order", "track_order", "cancel_order"}


class SmokeFailure(RuntimeError):
    """A fixed diagnostic safe to display without a response body or token."""


async def call(session, name: str, arguments: dict | None = None, *, expect_error: str | None = None) -> dict:
    """Call one tool; return `data`, or check the fixed rejection code. Never echoes output."""
    result = await session.call_tool(name, arguments or {})
    content = result.structuredContent
    if not isinstance(content, dict) or "description" in str(content).casefold():
        raise SmokeFailure(f"FAIL MCP {name}: unexpected response shape.")
    if expect_error is not None:
        error = content.get("error")
        if not result.isError or not isinstance(error, dict) or error.get("code") != expect_error:
            raise SmokeFailure(f"FAIL MCP {name}: expected {expect_error}.")
        return error
    data = content.get("data")
    if result.isError or content.get("error") is not None or not isinstance(data, dict):
        raise SmokeFailure(f"FAIL MCP {name}: expected a successful response.")
    return data


async def order_flow(session, search: dict, report: Callable[[str], None]) -> None:
    """get_menu -> add -> view -> clear_cart (refused) -> preview -> place -> track -> cancel."""
    restaurant_id = search["items"][0]["restaurant"]["id"]
    menu = await call(session, "get_menu", {"request": {"restaurant_id": restaurant_id}})
    eligible = [dish for dish in menu.get("items", []) if dish.get("safety", {}).get("status") == "eligible"]
    if not eligible:
        raise SmokeFailure("FAIL MCP get_menu: no eligible dish.")
    dish = min(eligible, key=lambda item: (float(item["price"]), item["id"]))
    report("PASS MCP get_menu")

    added = await call(session, "add_to_cart", {"request": {"dish_id": dish["id"], "quantity": 1}})
    if [(i.get("dish_id"), i.get("quantity")) for i in added.get("items", [])] != [(dish["id"], 1)]:
        raise SmokeFailure("FAIL MCP add_to_cart: cart does not hold exactly the added dish.")
    report("PASS MCP add_to_cart")
    cart = await call(session, "view_cart")
    if cart.get("version") != added.get("version") or cart.get("items") != added.get("items"):
        raise SmokeFailure("FAIL MCP view_cart: cart differs from add_to_cart result.")
    report("PASS MCP view_cart")

    await call(session, "clear_cart", expect_error="APPROVAL_REQUIRED")
    if await call(session, "view_cart") != cart:
        raise SmokeFailure("FAIL MCP clear_cart: the cart changed.")
    report("PASS MCP clear_cart refused without approval")

    preview = await call(session, "preview_order", {"request": {}})
    if not preview.get("confirmation_id") or not isinstance(preview.get("warning_codes"), list):
        raise SmokeFailure("FAIL MCP preview_order: no confirmation.")
    report(f"PASS MCP preview_order ({len(preview['warning_codes'])} warnings)")

    placed = await call(session, "place_order", {"request": {
        "confirmation_id": preview["confirmation_id"], "acknowledged_warnings": preview["warning_codes"]}})
    if placed.get("status") != "PLACED" or not placed.get("order_id"):
        raise SmokeFailure("FAIL MCP place_order: expected a PLACED order.")
    report("PASS MCP place_order")
    await call(session, "place_order", {"request": {
        "confirmation_id": preview["confirmation_id"], "acknowledged_warnings": preview["warning_codes"]}},
        expect_error="CONFIRMATION_USED")
    report("PASS MCP place_order reuse rejected")

    order = {"request": {"order_id": placed["order_id"]}}
    tracked = await call(session, "track_order", order)
    if tracked.get("order_id") != placed["order_id"] or not tracked.get("history"):
        raise SmokeFailure("FAIL MCP track_order: expected the placed order with history.")
    report(f"PASS MCP track_order ({tracked.get('status')})")
    cancelled = await call(session, "cancel_order", order)
    if cancelled.get("status") != "CANCELLED":
        raise SmokeFailure("FAIL MCP cancel_order: expected CANCELLED.")
    report("PASS MCP cancel_order")


def base_url(value: str) -> str:
    try:
        url = urlsplit(value)
        valid = (url.scheme in {"http", "https"} and url.hostname
                 and url.username is None and url.password is None
                 and url.path in {"", "/"} and not url.query and not url.fragment
                 and (url.port is None or 1 <= url.port <= 65535))
    except ValueError:
        valid = False
    if not valid:
        raise argparse.ArgumentTypeError(
            "Use an HTTP(S) base URL without credentials, a path, query or fragment."
        ) from None
    return value.rstrip("/")


async def run_smoke(url: str, *, timeout: float = 30,
                    report: Callable[[str], None] = print) -> None:
    url = base_url(url)
    stage = "/health"
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False, trust_env=False) as http:
            health = await http.get(url + "/health")
            if health.status_code != 200 or health.json() != {"status": "healthy"}:
                raise SmokeFailure("FAIL /health: expected HTTP 200 and healthy status.")
            report("PASS /health")

            stage = "eval token"
            response = await http.post(url + "/api/eval/token", json={
                "diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500,
            })
            if response.status_code != 200:
                raise SmokeFailure("FAIL eval token: expected HTTP 200; check database/catalogue and auth configuration.")
            body = response.json()
            if not isinstance(body, dict) or set(body) != {"token"} or not isinstance(body["token"], str) or not body["token"].strip():
                raise SmokeFailure("FAIL eval token: expected a token response.")
            token = body["token"]
            report("PASS eval token")

        stage = "MCP initialize"
        async with httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=timeout,
                                     follow_redirects=False, trust_env=False) as http:
            async with streamable_http_client(url + "/mcp", http_client=http) as (read, write, _):
                async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=timeout)) as session:
                    await session.initialize()
                    stage = "MCP list tools"
                    listed = await session.list_tools()
                    if not REQUIRED_TOOLS | {"get_user_profile", "clear_cart"} <= {tool.name for tool in listed.tools}:
                        raise SmokeFailure("FAIL MCP list tools: required tools missing.")
                    report("PASS MCP list tools")

                    stage = "MCP search"
                    result = await session.call_tool("search_restaurants", {"filters": {"limit": 5}})
                    content = result.structuredContent
                    data = content.get("data") if isinstance(content, dict) else None
                    if (result.isError or not isinstance(data, dict) or content.get("error") is not None
                            or data.get("city") != "Bengaluru" or not isinstance(data.get("items"), list)
                            or len(data["items"]) > 5):
                        raise SmokeFailure("FAIL MCP search: expected a successful city-scoped search response.")
                    report(f"PASS MCP search ({len(data['items'])} results)")
                    if not data["items"]:
                        raise SmokeFailure("FAIL MCP search: no results to order from.")
                    stage = "MCP order flow"
                    await order_flow(session, data, report)
    except SmokeFailure:
        raise
    except Exception:
        # Includes SDK exception groups: never display transport bodies, URLs or credentials.
        raise SmokeFailure(f"FAIL {stage}: request or protocol check failed.") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url", type=base_url)
    args = parser.parse_args(argv)
    # The SDK can log raw malformed responses. CLI diagnostics are fixed messages only.
    previous_logging = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        asyncio.run(run_smoke(args.base_url))
    except SmokeFailure as error:
        print(str(error), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("FAIL interrupted", file=sys.stderr)
        return 130
    finally:
        logging.disable(previous_logging)
    return 0


if __name__ == "__main__":
    sys.exit(main())
