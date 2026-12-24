"""Provider key rejection (LLM_AUTH_FAILED) and the JSON 500 inside CORS.

Offline: scripted fake errors and fake turns only. No model, database or network call.
"""
import asyncio
import logging
from uuid import uuid4

from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient
import pytest

from backend.agent import model as agent_model
from backend.agent.graph import ChatUser
from backend.api import chat as chat_api
from backend.config import Settings
from backend.main import create_app


FAKE_KEY = "AIzaFAKE-test-key-not-real-0123456789"
ALLOWED = "http://localhost:5173"
AUTH_FAILED = {"detail": {"code": "LLM_AUTH_FAILED", "message": "Genie's model key was rejected. Try again later."}}


class ProviderError(Exception):
    def __init__(self, code: int, text: str):
        super().__init__(text)
        self.code = code


def rejected(code: int) -> ProviderError:
    reason = "UNAUTHENTICATED" if code == 401 else "PERMISSION_DENIED"
    return ProviderError(code, f"{code} {reason}. API key not valid: {FAKE_KEY}")


def no_sleep_recorder():
    waits = []

    async def sleep(seconds):
        waits.append(seconds)
    return waits, sleep


@pytest.mark.parametrize("code", [401, 403])
def test_rejected_key_raises_auth_failed_at_once_without_key_text(code, caplog):
    calls = []
    waits, sleep = no_sleep_recorder()

    async def call():
        calls.append(1)
        raise rejected(code)

    caplog.set_level(logging.DEBUG)
    with pytest.raises(agent_model.ProviderAuthFailed) as error:
        asyncio.run(agent_model.invoke_with_retry(call, sleep=sleep))
    assert calls == [1] and waits == []  # never retried
    assert FAKE_KEY not in str(error.value) and "AIza" not in str(error.value)
    assert error.value.__cause__ is None and error.value.__suppress_context__
    assert FAKE_KEY not in caplog.text


def test_auth_failure_is_found_in_the_cause_chain_and_by_status_text():
    try:
        try:
            raise rejected(401)
        except ProviderError as inner:
            raise RuntimeError("wrapped") from inner
    except RuntimeError as wrapped:
        assert agent_model.is_auth_failure(wrapped)
    assert agent_model.is_auth_failure(Exception("401 UNAUTHENTICATED. API key not valid."))
    assert not agent_model.is_auth_failure(ProviderError(429, "429 RESOURCE_EXHAUSTED"))
    assert not agent_model.is_auth_failure(ProviderError(503, "503 UNAVAILABLE"))


def test_other_provider_errors_behave_as_before():
    waits, sleep = no_sleep_recorder()

    async def limited():
        raise ProviderError(429, "429 RESOURCE_EXHAUSTED")

    async def overloaded():
        raise ProviderError(503, "503 UNAVAILABLE")

    async def broken():
        raise ProviderError(500, "500 INTERNAL")

    with pytest.raises(agent_model.RateLimitExceeded):
        asyncio.run(agent_model.invoke_with_retry(limited, attempts=2, sleep=sleep))
    with pytest.raises(agent_model.ProviderUnavailable):
        asyncio.run(agent_model.invoke_with_retry(overloaded, attempts=2, sleep=sleep))
    with pytest.raises(ProviderError) as error:  # not temporary: raised unchanged, no retry
        asyncio.run(agent_model.invoke_with_retry(broken, attempts=3, sleep=sleep))
    assert error.value.code == 500 and len(waits) == 2


@pytest.fixture
def chat_app(monkeypatch):
    """The real app and routes, with authentication and the turn replaced by fakes (no DB, no MCP)."""
    app = create_app(Settings(_env_file=None, jwt_secret="x" * 40))

    async def fake_authenticate(token, settings, address_id=None):
        return ChatUser(user_id=uuid4(), token=token)
    monkeypatch.setattr(chat_api, "authenticate", fake_authenticate)
    app.state.chat_model_factory = lambda callbacks=None: object()
    return app


def fake_turn(error: Exception):
    async def run_turn(user, conversation_id, message, *, settings, model, connect):
        yield {"type": "conversation", "conversation_id": str(uuid4())}

        async def call():
            raise error
        await agent_model.invoke_with_retry(call, attempts=1, sleep=no_sleep_recorder()[1])
    return run_turn


@pytest.mark.parametrize("code", [401, 403])
def test_chat_returns_503_llm_auth_failed_without_key_text(chat_app, monkeypatch, code, caplog):
    monkeypatch.setattr(chat_api, "run_turn", fake_turn(rejected(code)))
    caplog.set_level(logging.DEBUG)
    with TestClient(chat_app, raise_server_exceptions=False) as client:
        response = client.post("/api/chat", headers={"Authorization": "Bearer t", "Origin": ALLOWED},
                               json={"message": "hi"})
    assert response.status_code == 503 and response.json() == AUTH_FAILED
    assert response.headers.get("access-control-allow-origin") == ALLOWED
    assert FAKE_KEY not in response.text and FAKE_KEY not in caplog.text


@pytest.mark.parametrize("route", ["approve", "decline"])
def test_approve_and_decline_map_auth_failed(chat_app, monkeypatch, route):
    async def raises(*args, **kwargs):
        raise agent_model.ProviderAuthFailed()
    monkeypatch.setattr(chat_api.flow, route, raises)
    with TestClient(chat_app, raise_server_exceptions=False) as client:
        response = client.post(f"/api/chat/{uuid4()}/{route}", headers={"Authorization": "Bearer t"})
    assert response.status_code == 503 and response.json() == AUTH_FAILED


@pytest.mark.parametrize(("error", "code"), [(ProviderError(429, "429 RESOURCE_EXHAUSTED"), "LLM_RATE_LIMITED"),
                                             (ProviderError(503, "503 UNAVAILABLE"), "LLM_UNAVAILABLE")])
def test_chat_rate_limit_and_overload_codes_are_unchanged(chat_app, monkeypatch, error, code):
    monkeypatch.setattr(chat_api, "run_turn", fake_turn(error))
    with TestClient(chat_app, raise_server_exceptions=False) as client:
        response = client.post("/api/chat", headers={"Authorization": "Bearer t"}, json={"message": "hi"})
    assert response.status_code == 503 and response.json()["detail"]["code"] == code


@pytest.fixture
def probe_app():
    app = create_app(Settings(_env_file=None))

    @app.get("/_probe/boom")
    def boom():
        raise RuntimeError(f"secret detail {FAKE_KEY}")

    @app.get("/_probe/handled")
    def handled():
        raise HTTPException(status_code=404, detail={"code": "NOT_HERE", "message": "x"})

    @app.get("/_probe/stream")
    def stream():
        return StreamingResponse(iter([b"event: status\ndata: 1\n\n", b"event: status\ndata: 2\n\n"]),
                                 media_type="text/event-stream")
    return app


def test_unhandled_error_is_json_500_with_cors_headers_and_logged_server_side(probe_app, caplog):
    caplog.set_level(logging.ERROR, logger="backend.errors")
    with TestClient(probe_app, raise_server_exceptions=False) as client:
        allowed = client.get("/_probe/boom", headers={"Origin": ALLOWED})
        other = client.get("/_probe/boom", headers={"Origin": "http://evil.example"})
    assert allowed.status_code == 500
    assert allowed.json() == {"detail": {"code": "INTERNAL_ERROR", "message": "Something went wrong."}}
    assert allowed.headers.get("access-control-allow-origin") == ALLOWED
    assert "secret detail" not in allowed.text and "Traceback" not in allowed.text
    assert other.status_code == 500 and "access-control-allow-origin" not in other.headers
    records = [r for r in caplog.records if r.name == "backend.errors"]
    assert records and records[0].exc_info is not None  # the traceback stays in the server log


def test_handled_errors_and_streams_are_unchanged(probe_app):
    with TestClient(probe_app, raise_server_exceptions=False) as client:
        handled = client.get("/_probe/handled", headers={"Origin": ALLOWED})
        stream = client.get("/_probe/stream", headers={"Origin": ALLOWED})
    assert handled.status_code == 404 and handled.json() == {"detail": {"code": "NOT_HERE", "message": "x"}}
    assert handled.headers.get("access-control-allow-origin") == ALLOWED
    assert stream.status_code == 200 and stream.headers["content-type"].startswith("text/event-stream")
    assert stream.text == "event: status\ndata: 1\n\nevent: status\ndata: 2\n\n"


@pytest.mark.parametrize("custom", [False, True])
def test_eval_runner_records_provider_auth_failed_and_aborts_the_whole_run(custom, monkeypatch, tmp_path, capsys):
    from contextlib import contextmanager
    from types import SimpleNamespace

    from evals import run_evals, scenarios

    calls = []

    @contextmanager
    def fake_environment(settings):
        yield SimpleNamespace(settings=settings)

    async def rejected_run(*args, **kwargs):
        calls.append(1)
        raise agent_model.ProviderAuthFailed()

    monkeypatch.setattr(run_evals, "eval_environment", fake_environment)
    monkeypatch.setattr(run_evals, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(run_evals, "PROGRESS", tmp_path / "results" / "in_progress.json")
    monkeypatch.setattr(run_evals, "model_factory", lambda *args: None)
    monkeypatch.setattr(run_evals, "scenario_factory", lambda *args: None)
    monkeypatch.setattr(run_evals, "run_case", rejected_run)
    monkeypatch.setattr(scenarios, "run_scenario", rejected_run)
    out = tmp_path / "check.json"

    with pytest.raises(SystemExit) as stop:
        run_evals.main(["--model", "fake", "--limit", "3", "--repeat", "2", "--out", str(out)]
                       + (["--custom"] if custom else []))
    assert "PROVIDER_AUTH_FAILED" in str(stop.value.code) and "No results were written" in str(stop.value.code)
    assert calls == [1]  # no further run or case after the rejected key
    assert "FAILED TO RUN (PROVIDER_AUTH_FAILED)" in capsys.readouterr().err
    assert not out.exists() and not (tmp_path / "results").exists()


def test_crash_causes_for_other_errors_are_unchanged():
    from evals.run_evals import crash_cause
    assert crash_cause(agent_model.RateLimitExceeded(3, None)) == "RATE_LIMIT"
    assert crash_cause(agent_model.ProviderUnavailable(3)) == "PROVIDER_UNAVAILABLE"
    assert crash_cause(ValueError("x")) == "ValueError"
