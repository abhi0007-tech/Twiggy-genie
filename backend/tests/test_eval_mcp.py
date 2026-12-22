import asyncio
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from secrets import token_urlsafe
import socket
from threading import Lock, Thread
import time
from uuid import UUID, uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient
import httpx
import jwt
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import LATEST_PROTOCOL_VERSION
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session
import uvicorn

from backend.config import Settings
from backend.database import get_db
from backend.models import Address, Restaurant, User, UserProfile
from backend.services.catalogue import CatalogueError


EVAL_INPUT = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
EXPECTED_MCP_TOOLS = {
    "get_user_profile", "search_restaurants", "get_menu", "add_to_cart", "view_cart",
    "update_cart_item", "remove_from_cart", "replace_cart_item", "clear_cart", "update_cart_constraints", "preview_order", "place_order",
    "track_order", "cancel_order", "list_orders",
}
RPC_HEADERS = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
               "Host": "127.0.0.1:8000"}


@pytest.fixture
def validation_client():
    from backend.main import create_app

    app = create_app(Settings(_env_file=None, jwt_secret=token_urlsafe(48)))
    app.dependency_overrides[get_db] = lambda: None
    with TestClient(app) as client:
        yield client


@pytest.mark.parametrize("body", [
    {**EVAL_INPUT, "diet": "vegan"}, {**EVAL_INPUT, "city": "Kolkata"},
    {**EVAL_INPUT, "budget": -1}, {**EVAL_INPUT, "budget": None},
    {**EVAL_INPUT, "budget": True}, {**EVAL_INPUT, "budget": "500"},
    {**EVAL_INPUT, "budget": "NaN"}, {**EVAL_INPUT, "budget": 1.001},
    {**EVAL_INPUT, "budget": 10000000000}, {**EVAL_INPUT, "allergens": "peanut"},
    {**EVAL_INPUT, "allergens": [""]}, {**EVAL_INPUT, "email": "unwanted@example.com"},
    {**EVAL_INPUT, "password": "synthetic-unwanted-password"}, {**EVAL_INPUT, "user_id": str(uuid4())},
    {"profile": EVAL_INPUT},
    {key: value for key, value in EVAL_INPUT.items() if key != "budget"},
    {key: value for key, value in EVAL_INPUT.items() if key != "allergens"},
])
def test_eval_invalid_input_returns_422_without_a_database(validation_client, body):
    response = validation_client.post("/api/eval/token", json=body)
    assert response.status_code == 422
    assert "synthetic-unwanted-password" not in response.text


def test_eval_does_not_accept_user_id_query(validation_client):
    response = validation_client.post("/api/eval/token", params={"user_id": str(uuid4())}, json=EVAL_INPUT)
    assert response.status_code == 422


def test_legacy_mcp_tokens_are_removed_and_not_accepted(monkeypatch):
    from backend.main import create_app

    monkeypatch.setenv("DEV_MCP_TOKEN_1", "synthetic-legacy-token")
    monkeypatch.setenv("DEV_MCP_TOKEN_2", "another-synthetic-legacy-token")
    settings = Settings(_env_file=None)
    assert "dev_mcp_token_1" not in Settings.model_fields
    assert "dev_mcp_token_2" not in Settings.model_fields
    with TestClient(create_app(settings)) as client:
        for headers in (RPC_HEADERS, {**RPC_HEADERS, "Authorization": "Bearer synthetic-legacy-token"}):
            response = client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
            assert response.status_code == 401
            assert response.headers["www-authenticate"].startswith("Bearer")


# Unexpected exceptions behind a tool's INTERNAL_ERROR, recorded by the test server:
# exception class and PostgreSQL SQLSTATE only, never messages, hosts or values.
SERVER_EXCEPTIONS: list[str] = []


def describe_exception(error: BaseException) -> str:
    original = getattr(error, "orig", None)
    sqlstate = getattr(original, "sqlstate", None) or getattr(error, "code", None)
    name = type(error).__name__ + (f"({type(original).__name__})" if original is not None else "")
    return f"{name} sqlstate={sqlstate}" if sqlstate else name


@pytest.fixture
def eval_app(db, monkeypatch):
    from backend.main import create_app
    from backend.mcp_server import server

    settings = Settings(_env_file=None, jwt_secret=token_urlsafe(48),
                        mcp_allowed_hosts=["127.0.0.1:*", "localhost:*", "twiggy-genie-test.example"])
    lock = Lock()

    @contextmanager
    def session_scope():
        # Serialize access to the test-owned outer connection, including SDK
        # initialize notifications that can overlap a subsequent HTTP request.
        with lock:
            with Session(bind=db, join_transaction_mode="create_savepoint", expire_on_commit=False) as session:
                try:
                    yield session
                except Exception as error:
                    if not isinstance(error, (CatalogueError, HTTPException)):
                        SERVER_EXCEPTIONS.append(describe_exception(error))
                    raise

    def override_db():
        with session_scope() as session:
            yield session

    monkeypatch.setattr(server, "get_session_factory", lambda: session_scope)
    app = create_app(settings)
    app.dependency_overrides[get_db] = override_db
    return app, settings, session_scope


@contextmanager
def serve_http(app):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    config = uvicorn.Config(app, host="127.0.0.1", port=port, http="h11", ws="none",
                            access_log=False, log_level="critical", log_config=None)
    server = uvicorn.Server(config)
    failures = []

    def run():
        try:
            server.run(sockets=[listener])
        except Exception:
            failures.append(True)

    thread = Thread(target=run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started and not failures and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(0.02)
        if not server.started:
            pytest.fail("Local HTTP test server failed to start.", pytrace=False)
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        listener.close()
        assert not thread.is_alive()


def create_eval(client, settings, **changes):
    response = client.post("/api/eval/token", json={**EVAL_INPUT, **changes})
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"token"}
    claims = jwt.decode(body["token"], settings.jwt_secret.get_secret_value(), algorithms=["HS256"])
    assert claims["exp"] - claims["iat"] == 7 * 24 * 60 * 60
    return body["token"], UUID(claims["sub"])


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.neon
class TestEvalAndMCP:
    def test_post_mcp_route_auth_and_host_regression_over_real_http(self, eval_app):
        app, settings, _ = eval_app
        initialize = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": LATEST_PROTOCOL_VERSION, "capabilities": {},
            "clientInfo": {"name": "route-regression", "version": "1"},
        }}
        with serve_http(app) as base, httpx.Client(
            base_url=base, timeout=15, trust_env=False, follow_redirects=False,
        ) as client:
            health = client.get("/health")
            assert health.status_code == 200
            assert health.json() == {"status": "healthy"}
            token, _ = create_eval(client, settings)
            headers = {**RPC_HEADERS, **bearer(token)}
            response = client.post("/mcp", headers=headers, json=initialize)
            # Explicit regression: no 404, slash redirect or doubled mount path.
            assert response.status_code == 200
            assert not response.is_redirect and "location" not in response.headers
            assert "result" in response.json()
            assert client.post("/mcp/mcp", headers=headers, json=initialize).status_code == 404

            listed = client.post("/mcp", headers=headers, json={
                "jsonrpc": "2.0", "id": 2, "method": "tools/list",
            })
            assert listed.status_code == 200
            assert {tool["name"] for tool in listed.json()["result"]["tools"]} == EXPECTED_MCP_TOOLS
            called = client.post("/mcp", headers=headers, json={
                "jsonrpc": "2.0", "id": 3, "method": "tools/call",
                "params": {"name": "get_user_profile", "arguments": {}},
            })
            assert called.status_code == 200
            result = called.json()["result"]
            assert not result.get("isError", False)
            assert result["structuredContent"] == client.get("/api/profile", headers=bearer(token)).json()

            for authorization in ({}, bearer("synthetic-invalid-token")):
                rejected = client.post("/mcp", headers={**RPC_HEADERS, **authorization}, json=initialize)
                assert rejected.status_code == 401
                assert rejected.headers["www-authenticate"].startswith("Bearer")
            public = client.post("/mcp", headers={**headers, "Host": "twiggy-genie-test.example"}, json=initialize)
            assert public.status_code == 200 and "result" in public.json()
            assert client.post("/mcp", headers={**headers, "Host": "unlisted.example"}, json=initialize).status_code == 421

    def test_concurrent_eval_users_keep_their_own_profiles_over_real_http(self, eval_app):
        app, settings, _ = eval_app
        with serve_http(app) as base, httpx.Client(base_url=base, timeout=15, trust_env=False) as client:
            first, first_id = create_eval(client, settings, diet="jain", allergens=["sesame"], budget=250)
            second, second_id = create_eval(client, settings, diet="nonveg", allergens=["soy"], budget=750)
            assert first_id != second_id
            first_profile = client.get("/api/profile", headers=bearer(first)).json()
            second_profile = client.get("/api/profile", headers=bearer(second)).json()
            assert first_profile != second_profile

            async def check_concurrent_profiles():
                ready = asyncio.Barrier(2)

                async def check_user(token, expected):
                    async with httpx.AsyncClient(headers=bearer(token), timeout=30, trust_env=False) as http:
                        async with streamable_http_client(base + "/mcp", http_client=http) as (read, write, _):
                            async with ClientSession(read, write) as session:
                                await session.initialize()
                                await asyncio.wait_for(ready.wait(), timeout=30)
                                results = await asyncio.gather(*(
                                    session.call_tool("get_user_profile") for _ in range(5)
                                ))
                                for result in results:
                                    assert not result.isError
                                    assert result.structuredContent == expected

                await asyncio.gather(check_user(first, first_profile), check_user(second, second_profile))

            asyncio.run(check_concurrent_profiles())

    def test_repeated_eval_input_creates_distinct_passwordless_users_and_rest_data(self, eval_app):
        app, settings, session_scope = eval_app
        with TestClient(app) as client:
            first, first_id = create_eval(client, settings)
            second, second_id = create_eval(client, settings)
            assert first_id != second_id
            with session_scope() as session:
                for user_id in (first_id, second_id):
                    user = session.get(User, user_id)
                    passwordless = user.email is None and user.password_hash is None
                    assert passwordless
                    assert session.scalar(select(func.count()).select_from(Address).where(Address.user_id == user_id)) == 1
                    assert session.get(UserProfile, user_id) is not None
                lat, lng = session.execute(select(func.avg(Restaurant.lat), func.avg(Restaurant.lng)).where(Restaurant.city == "Bengaluru")).one()
            initial = {"diet": "veg", "allergens": ["peanut"], "default_budget": "500.00"}
            assert client.get("/api/profile", headers=bearer(first)).json() == initial
            assert client.get("/api/profile", headers=bearer(second)).json() == initial
            changed = {"diet": "jain", "allergens": ["sesame"], "default_budget": "250.00"}
            assert client.put("/api/profile", headers=bearer(first), json=changed).status_code == 200
            assert client.get("/api/profile", headers=bearer(second)).json() == initial
            addresses = client.get("/api/addresses", headers=bearer(first)).json()
            assert len(addresses) == 1 and addresses[0]["city"] == "Bengaluru"
            assert Decimal(addresses[0]["lat"]) == lat.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
            assert Decimal(addresses[0]["lng"]) == lng.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
            foreign = f"/api/addresses/{addresses[0]['id']}"
            assert client.put(foreign, headers=bearer(second), json={"city": "Delhi"}).status_code == 404
            assert client.delete(foreign, headers=bearer(second)).status_code == 404

    def test_zero_budget_is_valid(self, eval_app):
        app, settings, _ = eval_app
        with TestClient(app) as client:
            token, _ = create_eval(client, settings, budget=0)
            assert client.get("/api/profile", headers=bearer(token)).json()["default_budget"] == "0.00"

    def test_eval_creation_is_atomic_when_address_write_fails(self, eval_app, monkeypatch):
        app, _, session_scope = eval_app
        def counts():
            with session_scope() as session:
                return [session.scalar(select(func.count()).select_from(model)) for model in (User, UserProfile, Address)]
        before = counts()
        real_flush = Session.flush

        def fail_address(session, *args, **kwargs):
            if any(isinstance(row, Address) for row in session.new):
                raise RuntimeError("Synthetic address failure")
            return real_flush(session, *args, **kwargs)

        monkeypatch.setattr(Session, "flush", fail_address)
        with TestClient(app, raise_server_exceptions=False) as client:
            assert client.post("/api/eval/token", json=EVAL_INPUT).status_code == 500
        assert counts() == before

    def test_mcp_rejects_missing_legacy_expired_and_tampered_tokens(self, eval_app):
        app, settings, _ = eval_app
        with TestClient(app) as client:
            token, user_id = create_eval(client, settings)
            now = datetime.now(timezone.utc)
            expired = jwt.encode({"sub": str(user_id), "iat": now - timedelta(days=8), "exp": now - timedelta(days=1)},
                                 settings.jwt_secret.get_secret_value(), algorithm="HS256")
            body, signature = token.rsplit(".", 1)
            tampered = body + "." + ("A" if signature[0] != "A" else "B") + signature[1:]
            for invalid in (None, "synthetic-legacy-token", expired, tampered):
                headers = {**RPC_HEADERS, **(bearer(invalid) if invalid else {})}
                response = client.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
                assert response.status_code == 401
                assert response.headers["www-authenticate"].startswith("Bearer")

    def test_mcp_host_and_origin_allowlists_remain_enabled(self, eval_app):
        app, settings, _ = eval_app
        request = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": LATEST_PROTOCOL_VERSION, "capabilities": {},
            "clientInfo": {"name": "isolated-test", "version": "1"},
        }}
        with TestClient(app) as client:
            token, _ = create_eval(client, settings)
            headers = {**RPC_HEADERS, **bearer(token)}
            public = client.post("/mcp", headers={**headers, "Host": "twiggy-genie-test.example"}, json=request)
            assert public.status_code == 200
            assert "result" in public.json()
            assert client.post("/mcp", headers={**headers, "Host": "unlisted.example"}, json=request).status_code == 421
            assert client.post("/mcp", headers={**headers, "Origin": "https://unlisted.example"}, json=request).status_code == 403

    def test_eval_and_login_tokens_are_isolated_over_real_http_and_mcp_sdk(self, eval_app):
        app, settings, _ = eval_app
        with serve_http(app) as base, httpx.Client(base_url=base, timeout=15, trust_env=False) as client:
            first, first_id = create_eval(client, settings)
            second, second_id = create_eval(client, settings)
            assert first_id != second_id
            first_profile = {"diet": "jain", "allergens": ["sesame"], "default_budget": "250.00"}
            assert client.put("/api/profile", headers=bearer(first), json=first_profile).status_code == 200
            second_profile = client.get("/api/profile", headers=bearer(second)).json()
            email = f"mcp-{uuid4().hex}@example.com"
            password = "Synthetic login password for HTTP test"
            assert client.post("/api/auth/register", json={"email": email, "password": password}).status_code == 201
            login = client.post("/api/auth/login", json={"email": email, "password": password})
            assert login.status_code == 200
            login_token = login.json()["access_token"]
            login_profile = {"diet": "eggetarian", "allergens": ["soy"], "default_budget": "100.00"}
            assert client.put("/api/profile", headers=bearer(login_token), json=login_profile).status_code == 200

            async def check_profiles():
                for token, expected in ((first, first_profile), (second, second_profile),
                                        (login_token, login_profile), (first, first_profile)):
                    async with httpx.AsyncClient(headers=bearer(token), timeout=15, trust_env=False) as http:
                        async with streamable_http_client(base + "/mcp", http_client=http) as (read, write, _):
                            async with ClientSession(read, write) as session:
                                await session.initialize()
                                tools = (await session.list_tools()).tools
                                assert {tool.name for tool in tools} == EXPECTED_MCP_TOOLS
                                profile_tool = next(tool for tool in tools if tool.name == "get_user_profile")
                                assert profile_tool.inputSchema.get("properties", {}) == {}
                                assert profile_tool.outputSchema is not None
                                assert {"diet", "allergens", "default_budget"} <= set(profile_tool.outputSchema["properties"])
                                result = await session.call_tool("get_user_profile")
                                assert not result.isError
                                assert result.structuredContent == expected
                                injected = await session.call_tool("get_user_profile", {"user_id": str(second_id)})
                                assert injected.isError or injected.structuredContent == expected
            asyncio.run(check_profiles())
