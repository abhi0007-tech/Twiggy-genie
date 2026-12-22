import json
from secrets import token_urlsafe

import httpx
import pytest

from backend.config import Settings
from backend.database import DatabaseConfigurationError
from backend.tests.test_eval_mcp import eval_app, serve_http  # noqa: F401
from backend.tests.test_neon_constraints import db, schema_engine  # noqa: F401
from mcp.types import LATEST_PROTOCOL_VERSION
from scripts import smoke_live


@pytest.mark.parametrize("environment", ["production", "prod"])
@pytest.mark.parametrize("database_url", [None, "", "malformed-sensitive-marker", "sqlite:///local.db"])
def test_production_rejects_missing_or_invalid_database_without_exposing_it(environment, database_url):
    from backend.main import create_app

    settings = Settings(_env_file=None, app_env=environment, jwt_secret=token_urlsafe(48),
                        database_url=database_url)
    with pytest.raises(DatabaseConfigurationError) as error:
        create_app(settings)
    assert "DATABASE_URL" in str(error.value)
    assert "malformed-sensitive-marker" not in str(error.value)


def test_production_environment_starts_uvicorn_without_opening_database(monkeypatch):
    from backend.main import create_app

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("JWT_SECRET", token_urlsafe(48))
    monkeypatch.setenv("DATABASE_URL", "postgresql://synthetic@database.invalid/test?sslmode=require")
    settings = Settings()
    assert settings.app_env == "production"
    with serve_http(create_app(settings)) as url, httpx.Client(trust_env=False) as http:
        response = http.get(url + "/health")
        assert response.status_code == 200
        assert response.json() == {"status": "healthy"}


@pytest.mark.parametrize("url", ["not-a-url", "https://user:sensitive-marker@example.com",
                               "https://example.com/mcp", "https://example.com?key=sensitive-marker",
                               "https://example.com/#sensitive-marker", "https://example.com:bad"])
def test_smoke_rejects_invalid_base_urls_without_echoing_input(url, capsys):
    with pytest.raises(SystemExit) as error:
        smoke_live.main([url])
    assert error.value.code == 2
    assert "sensitive-marker" not in capsys.readouterr().err


@pytest.mark.parametrize("stage", ["health-redirect", "health-body", "eval-error", "eval-body", "network"])
def test_smoke_cli_failure_is_nonzero_and_never_prints_response_data(monkeypatch, capsys, stage):
    original_client = httpx.AsyncClient

    def handle(request):
        assert request.headers.get("authorization") is None
        if stage == "network":
            raise httpx.ConnectError("sensitive-response-marker", request=request)
        if request.url.path == "/health":
            if stage == "health-redirect":
                return httpx.Response(307, headers={"location": "/elsewhere"})
            if stage == "health-body":
                return httpx.Response(200, json={"status": "sensitive-response-marker"})
            return httpx.Response(200, json={"status": "healthy"})
        assert request.url.path == "/api/eval/token"
        if stage == "eval-error":
            return httpx.Response(503, json={"detail": "sensitive-response-marker"})
        return httpx.Response(200, json={"token": "sensitive-response-marker", "unexpected": True})

    monkeypatch.setattr(smoke_live.httpx, "AsyncClient",
                        lambda **kwargs: original_client(transport=httpx.MockTransport(handle), **kwargs))
    assert smoke_live.main(["https://deployment.example"]) == 1
    captured = capsys.readouterr()
    assert "FAIL" in captured.err
    assert "sensitive-response-marker" not in captured.out + captured.err
    assert "Traceback" not in captured.err


@pytest.mark.parametrize("stage", ["mcp-redirect", "missing-tool", "search-error", "search-body"])
def test_smoke_mcp_failures_do_not_pass_or_expose_tokens(monkeypatch, capsys, stage):
    original_client = httpx.AsyncClient

    def handle(request):
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "healthy"})
        if request.url.path == "/api/eval/token":
            return httpx.Response(200, json={"token": "synthetic-sensitive-token-marker"})
        assert request.url.path == "/mcp"
        authenticated = request.headers.get("authorization") == "Bearer synthetic-sensitive-token-marker"
        assert authenticated
        if stage == "mcp-redirect":
            return httpx.Response(307, headers={"location": "/mcp/"})
        rpc = json.loads(request.content)
        if rpc["method"] == "notifications/initialized":
            return httpx.Response(202)
        if rpc["method"] == "initialize":
            result = {"protocolVersion": LATEST_PROTOCOL_VERSION, "capabilities": {"tools": {}},
                      "serverInfo": {"name": "synthetic", "version": "1"}}
        elif rpc["method"] == "tools/list":
            names = sorted(smoke_live.REQUIRED_TOOLS | {"get_user_profile", "clear_cart"})
            if stage == "missing-tool":
                names.remove("search_restaurants")
            result = {"tools": [{"name": name, "inputSchema": {"type": "object"}} for name in names]}
        else:
            assert rpc["method"] == "tools/call"
            result = {"isError": stage == "search-error", "structuredContent": {"data": {"items": []}},
                      "content": [{"type": "text", "text": "synthetic-sensitive-response-marker"}]}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": rpc["id"], "result": result})

    monkeypatch.setattr(smoke_live.httpx, "AsyncClient",
                        lambda **kwargs: original_client(transport=httpx.MockTransport(handle), **kwargs))
    assert smoke_live.main(["https://deployment.example"]) == 1
    captured = capsys.readouterr()
    assert "FAIL MCP" in captured.err
    assert "PASS MCP search" not in captured.out
    assert "synthetic-sensitive-" not in captured.out + captured.err
    assert "Traceback" not in captured.err


@pytest.mark.neon
def test_smoke_over_fresh_http_server_with_rollback(eval_app, capsys):
    app, _, _ = eval_app
    with serve_http(app) as url:
        assert smoke_live.main([url]) == 0
    captured = capsys.readouterr()
    assert "PASS /health" in captured.out
    assert "PASS eval token" in captured.out
    assert "PASS MCP list tools" in captured.out
    assert "PASS MCP search (5 results)" in captured.out
    for step in ("get_menu", "add_to_cart", "view_cart", "clear_cart refused without approval", "preview_order",
                 "place_order", "place_order reuse rejected", "track_order (PLACED)", "cancel_order"):
        assert f"PASS MCP {step}" in captured.out
    assert "FAIL" not in captured.out + captured.err
    assert "Bearer" not in captured.out + captured.err
    assert "eyJ" not in captured.out + captured.err
