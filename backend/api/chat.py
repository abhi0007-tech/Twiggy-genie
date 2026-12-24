"""POST /api/chat: one Genie turn, returned as the final reply plus its events.

The bearer token is the only identity. Genie reaches the commerce rules through this
same app's /mcp endpoint (in process) with that token, like any external assistant.
"""
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
import httpx
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from starlette.concurrency import run_in_threadpool

from backend import database
from backend.agent.graph import ChatUser, run_turn
from backend.agent.model import (LLMConfigurationError, ProviderAuthFailed, ProviderUnavailable, RateLimitExceeded,
                                 TokenUsageRecorder, build_chat_model)
from backend.agent.tools import GenieTools
from backend.approval import flow
from backend.api.profile import no_query_parameters
from backend.auth import get_auth_settings, require_bearer_token, resolve_current_user
from backend.config import Settings


router = APIRouter(prefix="/api", tags=["chat"], dependencies=[Depends(no_query_parameters)])
MAX_MESSAGE_CHARS = 2000
# Fixed text: the provider's own error message is never passed on, so no key text can leak.
LLM_AUTH_FAILED = {"code": "LLM_AUTH_FAILED", "message": "Genie's model key was rejected. Try again later."}


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_MESSAGE_CHARS)]
    # Omit to start a new chat (fresh chat allergies and request limits).
    conversation_id: UUID | None = None


class ChatResponse(BaseModel):
    conversation_id: UUID
    reply: str
    events: list[dict] = Field(default_factory=list)
    usage: dict[str, int] = Field(default_factory=dict)


class ApproveRequest(BaseModel):
    """The Confirm button. Only the ticked warnings box: never an ID or an amount."""
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    acknowledge_warnings: bool = False


def mcp_base(settings: Settings) -> str:
    url = settings.mcp_server_url.rstrip("/")
    return url[: -len("/mcp")] if url.endswith("/mcp") else url


async def authenticate(token: str, settings: Settings) -> ChatUser:
    def resolve():
        # A short session: none is held open while the agent calls /mcp.
        with database.get_session_factory()() as session:
            return resolve_current_user(token, session, settings).id
    return ChatUser(user_id=await run_in_threadpool(resolve), token=token)


def connector(app, settings: Settings):
    def in_process_client(headers=None, timeout=None, auth=None):
        # The public MCP URL keeps the Host header inside MCP_ALLOWED_HOSTS.
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), headers=headers, timeout=timeout, auth=auth)

    async def connect(user_token: str, conversation_id: UUID) -> GenieTools:
        return await GenieTools.connect(mcp_base(settings), user_token, settings, conversation_id,
                                        httpx_client_factory=in_process_client)
    return connect


@router.post("/chat", response_model=ChatResponse)
async def chat(data: ChatRequest, request: Request, token: str = Depends(require_bearer_token),
               settings: Settings = Depends(get_auth_settings)) -> ChatResponse:
    user = await authenticate(token, settings)
    recorder = TokenUsageRecorder()
    factory = getattr(request.app.state, "chat_model_factory", None)
    try:
        model = factory(callbacks=[recorder]) if factory else build_chat_model(settings, callbacks=[recorder])
    except LLMConfigurationError as error:
        raise HTTPException(status_code=503, detail={"code": "LLM_NOT_CONFIGURED", "message": str(error)}) from None

    connect = connector(request.app, settings)

    events = []
    try:
        async for event in run_turn(user, data.conversation_id, data.message,
                                    settings=settings, model=model, connect=connect):
            events.append(event)
    except RateLimitExceeded as error:
        raise HTTPException(status_code=503, detail={"code": "LLM_RATE_LIMITED", "message": str(error)}) from None
    except ProviderUnavailable as error:
        raise HTTPException(status_code=503, detail={"code": "LLM_UNAVAILABLE", "message": str(error)}) from None
    except ProviderAuthFailed:
        raise HTTPException(status_code=503, detail=LLM_AUTH_FAILED) from None
    final = events[-1]
    return ChatResponse(conversation_id=final["conversation_id"], reply=final["content"], events=events,
                        usage={"input_tokens": recorder.input_tokens, "output_tokens": recorder.output_tokens,
                               "model_calls": len(recorder.calls)})


@router.post("/chat/{conversation_id}/approve", response_model=ChatResponse)
async def approve(conversation_id: UUID, request: Request, data: ApproveRequest | None = None,
                  token: str = Depends(require_bearer_token),
                  settings: Settings = Depends(get_auth_settings)) -> ChatResponse:
    """The Confirm button: runs the conversation's stored pending approval, nothing else."""
    user = await authenticate(token, settings)
    try:  # No model call happens here today; this keeps a rejected key handled if one is added.
        reply, events = await flow.approve(user, conversation_id, settings=settings,
                                           connect=connector(request.app, settings),
                                           acknowledge=(data or ApproveRequest()).acknowledge_warnings)
        await flow.save_exchange(user, conversation_id, settings, "(pressed Confirm)", reply)
    except ProviderAuthFailed:
        raise HTTPException(status_code=503, detail=LLM_AUTH_FAILED) from None
    return ChatResponse(conversation_id=conversation_id, reply=reply, events=events)


@router.post("/chat/{conversation_id}/decline", response_model=ChatResponse)
async def decline(conversation_id: UUID, token: str = Depends(require_bearer_token),
                  settings: Settings = Depends(get_auth_settings)) -> ChatResponse:
    """The Decline button: drops the stored pending approval."""
    user = await authenticate(token, settings)
    try:  # No model call happens here today; this keeps a rejected key handled if one is added.
        reply, events = await flow.decline(user, conversation_id, settings=settings)
        await flow.save_exchange(user, conversation_id, settings, "(pressed Decline)", reply)
    except ProviderAuthFailed:
        raise HTTPException(status_code=503, detail=LLM_AUTH_FAILED) from None
    return ChatResponse(conversation_id=conversation_id, reply=reply, events=events)
