"""Check an existing deployment. Each run creates one persistent eval identity.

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


class SmokeFailure(RuntimeError):
    """A fixed diagnostic safe to display without a response body or token."""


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
                    if not {"get_user_profile", "search_restaurants", "get_menu"} <= {tool.name for tool in listed.tools}:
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
