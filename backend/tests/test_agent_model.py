"""Agent model plumbing with scripted fake models only. No real LLM call is made."""
import asyncio
import warnings

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
import pytest

from backend.agent import model as agent_model
from backend.agent.model import (
    LLMConfigurationError, RateLimitExceeded, TokenUsageRecorder, build_chat_model, invoke_with_retry,
    is_rate_limit, retry_after_seconds,
)
from backend.config import Settings
from backend.tests.test_catalogue_mcp import isolated_tools  # noqa: F401


SYNTHETIC_KEY = "synthetic-llm-key-not-real"


def settings(**values):
    return Settings(_env_file=None, **values)


@pytest.mark.parametrize("values, missing", [
    ({}, "LLM_PROVIDER, LLM_MODEL, LLM_API_KEY"),
    ({"llm_provider": "google_genai", "llm_model": "m"}, "LLM_API_KEY"),
    ({"llm_provider": "google_genai", "llm_api_key": SYNTHETIC_KEY}, "LLM_MODEL"),
    ({"llm_model": "m", "llm_api_key": SYNTHETIC_KEY}, "LLM_PROVIDER"),
    ({"llm_provider": " ", "llm_model": "m", "llm_api_key": SYNTHETIC_KEY}, "LLM_PROVIDER"),
])
def test_missing_settings_fail_clearly_without_values(values, missing):
    with pytest.raises(LLMConfigurationError) as error:
        build_chat_model(settings(**values))
    assert str(error.value) == f"Set {missing} to use the agent model."
    assert SYNTHETIC_KEY not in str(error.value)


def test_unsupported_provider_is_rejected():
    with pytest.raises(LLMConfigurationError, match="LLM_PROVIDER must be google_genai"):
        build_chat_model(settings(llm_provider="openai", llm_model="m", llm_api_key=SYNTHETIC_KEY))


@pytest.mark.parametrize("provider", ["google_genai", "Gemini", "google"])
def test_builds_gemini_with_temperature_zero_and_no_client_retries(provider):
    chat = build_chat_model(settings(llm_provider=provider, llm_model="synthetic-model", llm_api_key=SYNTHETIC_KEY))
    assert type(chat).__name__ == "ChatGoogleGenerativeAI"
    assert chat.temperature == 0 and chat.max_retries == 0
    assert chat.model.endswith("synthetic-model")
    assert SYNTHETIC_KEY not in repr(chat)


@pytest.mark.parametrize("model", ["gemini-3.5-flash-lite", "models/gemini-3.5-flash-lite", "Gemini-3.5-Flash-Lite"])
def test_fixed_sampling_model_gets_no_temperature_and_no_warning(model):
    """Built offline; the suite's -W error turns the integration's sampling warning into a failure."""
    from langchain_core.messages import HumanMessage

    chat = build_chat_model(settings(llm_provider="google_genai", llm_model=model, llm_api_key=SYNTHETIC_KEY))
    assert chat.temperature is None and chat.max_retries == 0
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        request = chat._prepare_request([HumanMessage("hi")])
    assert request["config"].temperature is None


def test_usage_recorder_records_input_and_output_tokens_per_call():
    fake = GenericFakeChatModel(messages=iter([
        AIMessage(content="one", usage_metadata={"input_tokens": 11, "output_tokens": 3, "total_tokens": 14}),
        AIMessage(content="two", usage_metadata={"input_tokens": 20, "output_tokens": 5, "total_tokens": 25}),
    ]))
    recorder = TokenUsageRecorder()
    for _ in range(2):
        fake.invoke("hello", config={"callbacks": [recorder]})
    assert [(c.input_tokens, c.output_tokens, c.total_tokens) for c in recorder.calls] == [(11, 3, 14), (20, 5, 25)]
    assert recorder.input_tokens == 31 and recorder.output_tokens == 8


class Synthetic429(Exception):
    code = 429

    def __str__(self):
        return "429 RESOURCE_EXHAUSTED. Please retry in 7.5s."


def test_rate_limit_detection_and_suggested_delay():
    assert is_rate_limit(Synthetic429()) and retry_after_seconds(Synthetic429()) == 7.5
    assert retry_after_seconds(Exception('{"retryDelay": "23s"}')) == 23
    assert not is_rate_limit(ValueError("bad request"))
    wrapped = RuntimeError("wrapper")
    wrapped.__cause__ = Synthetic429()
    assert is_rate_limit(wrapped)


def test_retry_waits_then_succeeds():
    waits, outcomes = [], [Synthetic429(), Synthetic429(), "done"]

    async def call():
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    async def sleep(seconds):
        waits.append(seconds)

    assert asyncio.run(invoke_with_retry(call, sleep=sleep)) == "done"
    assert waits == [7.5, 7.5]


def test_retry_reports_the_limit_clearly_after_repeated_failures():
    waits, calls = [], []

    async def call():
        calls.append(1)
        raise Synthetic429()

    async def sleep(seconds):
        waits.append(seconds)

    with pytest.raises(RateLimitExceeded) as error:
        asyncio.run(invoke_with_retry(call, attempts=3, sleep=sleep))
    assert len(calls) == 3 and len(waits) == 2
    assert "rate limit or quota reached: 3 attempts failed with HTTP 429" in str(error.value)
    assert "wait about 8 s" in str(error.value)


def test_backoff_without_a_suggested_delay_is_short_and_capped():
    waits = []

    class Plain429(Exception):
        code = 429

    async def call():
        raise Plain429()

    async def sleep(seconds):
        waits.append(seconds)

    with pytest.raises(RateLimitExceeded):
        asyncio.run(invoke_with_retry(call, attempts=4, base_delay=2, max_delay=5, sleep=sleep))
    assert waits == [2, 4, 5]


def test_non_rate_limit_errors_are_not_retried():
    calls = []

    async def call():
        calls.append(1)
        raise ValueError("schema rejected")

    with pytest.raises(ValueError):
        asyncio.run(invoke_with_retry(call, sleep=lambda _: asyncio.sleep(0)))
    assert calls == [1]
    assert agent_model.GOOGLE_PROVIDERS == {"google_genai", "google", "gemini"}


def test_every_published_mcp_tool_schema_converts_to_a_gemini_declaration_with_its_exact_name(isolated_tools):
    """Offline guard for Gemini schema support; the real API accepted these in a one-off check."""
    from langchain_google_genai._function_utils import convert_to_genai_function_declarations

    from backend.tests.test_eval_mcp import EXPECTED_MCP_TOOLS

    tools = asyncio.run(isolated_tools[0].list_tools())
    assert {tool.name for tool in tools} == EXPECTED_MCP_TOOLS
    for tool in tools:
        declaration = convert_to_genai_function_declarations([{
            "type": "function",
            "function": {"name": tool.name, "description": tool.description, "parameters": tool.inputSchema},
        }])[0].function_declarations[0]
        assert declaration.name == tool.name
        schema = declaration.parameters
        assert sorted((schema.properties if schema else None) or {}) == sorted(tool.inputSchema.get("properties", {}))
    # Nested request fields survive $ref resolution.
    place = next(t for t in tools if t.name == "place_order")
    declaration = convert_to_genai_function_declarations([{"type": "function", "function": {
        "name": place.name, "description": place.description, "parameters": place.inputSchema}}])[0]
    request = declaration.function_declarations[0].parameters.properties["request"]
    assert set(request.required) == {"confirmation_id", "acknowledged_warnings"}


def test_provider_overload_503_is_retried_then_reported_clearly():
    """Proven by the first full eval: five turns failed at once on 503 UNAVAILABLE."""
    class Overloaded(Exception):
        code = 503

    calls, waits = [], []

    async def sleep(seconds):
        waits.append(seconds)

    async def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise Overloaded("503 UNAVAILABLE. This model is currently experiencing high demand.")
        return "ok"

    assert asyncio.run(agent_model.invoke_with_retry(flaky, sleep=sleep)) == "ok"
    assert len(calls) == 3 and waits == [2.0, 4.0]

    async def always():
        raise Overloaded("503 UNAVAILABLE")

    with pytest.raises(agent_model.ProviderUnavailable) as error:
        asyncio.run(agent_model.invoke_with_retry(always, attempts=2, sleep=sleep))
    assert "temporarily overloaded" in str(error.value) and "503" in str(error.value)


def test_a_dropped_connection_is_retried_then_succeeds():
    """Seen in a real Hinglish eval run: httpx RemoteProtocolError crashed the turn on the first try."""
    import httpx
    calls, waits = [], []

    async def sleep(seconds):
        waits.append(seconds)

    async def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise httpx.RemoteProtocolError("Server disconnected without sending a response.")
        return "ok"

    assert asyncio.run(invoke_with_retry(flaky, sleep=sleep)) == "ok"
    assert len(calls) == 2 and waits == [2.0]


def test_a_connection_that_keeps_dropping_ends_as_llm_unavailable():
    import httpx
    from backend.api.chat import turn_error
    calls = []

    async def always():
        calls.append(1)
        raise httpx.ConnectError("connection refused")

    async def sleep(_):
        return None

    with pytest.raises(agent_model.ProviderUnavailable) as error:
        asyncio.run(invoke_with_retry(always, attempts=3, sleep=sleep))
    assert len(calls) == 3
    assert "connection to the model provider dropped" in str(error.value) and "503" not in str(error.value)
    assert turn_error(error.value)["code"] == "LLM_UNAVAILABLE"

    timeouts = []

    async def slow():
        timeouts.append(1)
        raise httpx.ReadTimeout("read timed out")

    with pytest.raises(agent_model.ProviderUnavailable):
        asyncio.run(invoke_with_retry(slow, attempts=2, sleep=sleep))
    assert len(timeouts) == 2


def test_an_auth_failure_is_still_not_retried_even_when_wrapped_around_a_connection_error():
    import httpx
    calls = []

    class Rejected(Exception):
        code = 401

    async def call():
        calls.append(1)
        try:
            raise httpx.RemoteProtocolError("disconnected")
        except httpx.RemoteProtocolError as cause:
            raise Rejected("401 UNAUTHENTICATED") from cause

    with pytest.raises(agent_model.ProviderAuthFailed):
        asyncio.run(invoke_with_retry(call, sleep=lambda _: asyncio.sleep(0)))
    assert calls == [1]
