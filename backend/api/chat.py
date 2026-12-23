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
from backend.agent.model import LLMConfigurationError, RateLimitExceeded, TokenUsageRecorder, build_chat_model
from backend.agent.tools import GenieTools
from backend.api.profile import no_query_parameters
from backend.auth import get_auth_settings, require_bearer_token, resolve_current_user
from backend.config import Settings


router = APIRouter(prefix="/api", tags=["chat"], dependencies=[Depends(no_query_parameters)])
MAX_MESSAGE_CHARS = 2000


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


def mcp_base(settings: Settings) -> str:
    url = settings.mcp_server_url.rstrip("/")
    return url[: -len("/mcp")] if url.endswith("/mcp") else url


@router.post("/chat", response_model=ChatResponse)
async def chat(data: ChatRequest, request: Request, token: str = Depends(require_bearer_token),
               settings: Settings = Depends(get_auth_settings)) -> ChatResponse:
    def authenticate():
        # A short session: none is held open while the agent calls /mcp.
        with database.get_session_factory()() as session:
            return resolve_current_user(token, session, settings).id

    user_id = await run_in_threadpool(authenticate)
    recorder = TokenUsageRecorder()
    factory = getattr(request.app.state, "chat_model_factory", None)
    try:
        model = factory(callbacks=[recorder]) if factory else build_chat_model(settings, callbacks=[recorder])
    except LLMConfigurationError as error:
        raise HTTPException(status_code=503, detail={"code": "LLM_NOT_CONFIGURED", "message": str(error)}) from None

    app = request.app

    def in_process_client(headers=None, timeout=None, auth=None):
        # The public MCP URL keeps the Host header inside MCP_ALLOWED_HOSTS.
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), headers=headers, timeout=timeout, auth=auth)

    async def connect(user_token: str, conversation_id: UUID) -> GenieTools:
        return await GenieTools.connect(mcp_base(settings), user_token, settings, conversation_id,
                                        httpx_client_factory=in_process_client)

    events = []
    try:
        async for event in run_turn(ChatUser(user_id=user_id, token=token), data.conversation_id, data.message,
                                    settings=settings, model=model, connect=connect):
            events.append(event)
    except RateLimitExceeded as error:
        raise HTTPException(status_code=503, detail={"code": "LLM_RATE_LIMITED", "message": str(error)}) from None
    final = events[-1]
    return ChatResponse(conversation_id=final["conversation_id"], reply=final["content"], events=events,
                        usage={"input_tokens": recorder.input_tokens, "output_tokens": recorder.output_tokens,
                               "model_calls": len(recorder.calls)})
