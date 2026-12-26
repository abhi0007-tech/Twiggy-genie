"""Chat model construction, token-usage recording and rate-limit retries for the agent.

The model only proposes tool calls. Authorization stays in application code and
services; nothing here grants or checks permissions.
"""
import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
import logging
import re
from typing import Any

import httpx
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models import BaseChatModel
from langchain_core.outputs import LLMResult

from backend.config import Settings


logger = logging.getLogger(__name__)

GOOGLE_PROVIDERS = {"google_genai", "google", "gemini"}


class LLMConfigurationError(RuntimeError):
    """A missing or unsupported LLM setting. Messages name settings, never values."""


class RateLimitExceeded(RuntimeError):
    """The provider kept returning rate-limit errors after every retry."""

    def __init__(self, attempts: int, retry_after: float | None):
        hint = f" The provider asked to wait about {retry_after:.0f} s." if retry_after else ""
        super().__init__(
            f"LLM rate limit or quota reached: {attempts} attempts failed with HTTP 429.{hint} "
            "The free tier allows a limited number of requests per minute and per day; "
            "wait and try again later.")
        self.attempts = attempts
        self.retry_after = retry_after


class ProviderUnavailable(RuntimeError):
    """The provider kept answering 503 UNAVAILABLE (temporary overload), or the connection kept dropping, after every retry."""

    def __init__(self, attempts: int, *, connection: bool = False):
        cause = ("the connection to the model provider dropped" if connection
                 else "failed with HTTP 503 UNAVAILABLE")
        super().__init__(f"The model provider is temporarily {'unreachable' if connection else 'overloaded'}: "
                         f"{attempts} attempts {cause}. Try again in a minute.")
        self.attempts = attempts


class ProviderAuthFailed(RuntimeError):
    """The provider rejected the API key (HTTP 401 or 403). Never retried.

    The message is fixed: it never carries the provider's error text, so no key
    fragment can reach a response, a log or an eval report.
    """

    def __init__(self):
        super().__init__("The model provider rejected the API key (HTTP 401/403).")


@dataclass(frozen=True)
class TokenUsage:
    model: str | None
    input_tokens: int
    output_tokens: int
    total_tokens: int


class TokenUsageRecorder(BaseCallbackHandler):
    """Records input/output tokens for every chat-model call it is attached to."""

    def __init__(self):
        self.calls: list[TokenUsage] = []

    def on_llm_end(self, response: LLMResult, **kwargs: Any) -> None:
        for generations in response.generations:
            for generation in generations:
                message = getattr(generation, "message", None)
                usage = getattr(message, "usage_metadata", None) or {}
                metadata = getattr(message, "response_metadata", None) or {}
                record = TokenUsage(model=metadata.get("model_name"),
                                    input_tokens=int(usage.get("input_tokens", 0)),
                                    output_tokens=int(usage.get("output_tokens", 0)),
                                    total_tokens=int(usage.get("total_tokens", 0)))
                self.calls.append(record)
                logger.info("LLM call tokens: input=%d output=%d total=%d",
                            record.input_tokens, record.output_tokens, record.total_tokens)

    @property
    def input_tokens(self) -> int:
        return sum(call.input_tokens for call in self.calls)

    @property
    def output_tokens(self) -> int:
        return sum(call.output_tokens for call in self.calls)


def _required(settings: Settings) -> tuple[str, str, str]:
    missing = [name for name, value in (("LLM_PROVIDER", settings.llm_provider), ("LLM_MODEL", settings.llm_model),
                                        ("LLM_API_KEY", settings.llm_api_key))
               if value is None or not (value.get_secret_value() if hasattr(value, "get_secret_value") else value).strip()]
    if missing:
        raise LLMConfigurationError(f"Set {', '.join(missing)} to use the agent model.")
    provider = settings.llm_provider.strip().lower()
    if provider not in GOOGLE_PROVIDERS:
        raise LLMConfigurationError("LLM_PROVIDER must be google_genai (aliases: google, gemini).")
    return provider, settings.llm_model.strip(), settings.llm_api_key.get_secret_value().strip()


# Gemini 3.5 Flash Lite uses fixed sampling: the API ignores temperature/top_p/top_k,
# and langchain-google-genai warns and drops them if they are set. So temperature is
# not passed for it, and its replies can vary between runs. Other models keep temperature 0.
FIXED_SAMPLING_MODELS = {"gemini-3.5-flash-lite"}


def uses_fixed_sampling(model: str) -> bool:
    return model.strip().lower().rsplit("/", 1)[-1] in FIXED_SAMPLING_MODELS


def build_chat_model(settings: Settings, *, callbacks: list[BaseCallbackHandler] | None = None) -> BaseChatModel:
    """Build the configured chat model, with temperature 0 where the model supports it.

    Retries are handled by `invoke_with_retry`, so the client's own retries are off.
    """
    _, model, api_key = _required(settings)
    from langchain_google_genai import ChatGoogleGenerativeAI

    sampling = {} if uses_fixed_sampling(model) else {"temperature": 0}
    return ChatGoogleGenerativeAI(model=model, google_api_key=api_key, max_retries=0,
                                  callbacks=callbacks, **sampling)


def _status(error: BaseException) -> int | None:
    for name in ("code", "status_code", "status"):
        value = getattr(error, name, None)
        if isinstance(value, int):
            return value
    response = getattr(error, "response", None)
    return getattr(response, "status_code", None)


def is_rate_limit(error: BaseException) -> bool:
    current: BaseException | None = error
    while current is not None:
        if _status(current) == 429 or "RESOURCE_EXHAUSTED" in str(current) or "429" in str(current)[:40]:
            return True
        current = current.__cause__ or current.__context__
    return False


def is_auth_failure(error: BaseException) -> bool:
    """The provider refused the credentials (HTTP 401 UNAUTHENTICATED or 403 PERMISSION_DENIED)."""
    current: BaseException | None = error
    while current is not None:
        head = str(current)[:40]
        if _status(current) in (401, 403) or "UNAUTHENTICATED" in head or "PERMISSION_DENIED" in head:
            return True
        current = current.__cause__ or current.__context__
    return False


def is_unavailable(error: BaseException) -> bool:
    """A temporary provider overload (HTTP 503 UNAVAILABLE): safe to retry after a wait."""
    current: BaseException | None = error
    while current is not None:
        if _status(current) == 503 or "UNAVAILABLE" in str(current)[:200]:
            return True
        current = current.__cause__ or current.__context__
    return False


CONNECTION_ERRORS = (httpx.RemoteProtocolError, httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout)


def is_connection_error(error: BaseException) -> bool:
    """A transient connection failure (dropped, refused or timed out): safe to retry after a wait."""
    current: BaseException | None = error
    while current is not None:
        if isinstance(current, CONNECTION_ERRORS):
            return True
        current = current.__cause__ or current.__context__
    return False


def retry_after_seconds(error: BaseException) -> float | None:
    """Read Gemini's suggested delay ("retryDelay": "23s" or "retry in 23.1s"), if present."""
    match = re.search(r"retry(?:Delay)?['\"]?\s*[:=]?\s*['\"]?(?:in\s+)?(\d+(?:\.\d+)?)\s*s", str(error), re.I)
    return float(match.group(1)) if match else None


async def invoke_with_retry(call: Callable[[], Awaitable[Any]], *, attempts: int = 3, base_delay: float = 2.0,
                            max_delay: float = 30.0, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> Any:
    """Run one model call, waiting briefly and retrying only on temporary errors.

    Temporary means a rate limit (429), a provider overload (503 UNAVAILABLE) or a
    dropped, refused or timed-out connection (`CONNECTION_ERRORS`).
    After `attempts` failed tries, raise RateLimitExceeded or ProviderUnavailable with
    a clear message. A rejected key (401/403) raises ProviderAuthFailed at once, with
    no retry and no provider text. Other errors are raised immediately.
    """
    retry_after = None
    for attempt in range(1, attempts + 1):
        try:
            return await call()
        except Exception as error:
            if is_auth_failure(error):
                logger.warning("LLM call rejected: the provider refused the API key (HTTP 401/403).")
                raise ProviderAuthFailed() from None
            limited = is_rate_limit(error)
            dropped = not limited and not is_unavailable(error) and is_connection_error(error)
            if not limited and not dropped and not is_unavailable(error):
                raise
            retry_after = retry_after_seconds(error)
            if attempt == attempts:
                raise (RateLimitExceeded(attempts, retry_after) if limited
                       else ProviderUnavailable(attempts, connection=dropped)) from None
            delay = min(max_delay, retry_after if retry_after is not None else base_delay * 2 ** (attempt - 1))
            logger.warning("LLM %s (attempt %d of %d); retrying in %.1f s.",
                           "rate limited" if limited else "connection dropped" if dropped else "unavailable",
                           attempt, attempts, delay)
            await sleep(delay)
    raise AssertionError("unreachable")
