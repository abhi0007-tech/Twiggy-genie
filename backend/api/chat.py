"""POST /api/chat and /api/chat/stream: one Genie turn, as JSON or as server-sent events.

The bearer token is the only identity. Genie reaches the commerce rules through this
same app's /mcp endpoint (in process) with that token, like any external assistant.
Both routes run the same run_turn generator, so they produce the same events; the
stream only sends each one as soon as it exists. Text arrives as whole messages,
already guarded (guard_order_claim runs inside run_turn before a text event exists).
"""
import asyncio
import json
import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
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
from backend.services import catalogue, conversations


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["chat"], dependencies=[Depends(no_query_parameters)])
MAX_MESSAGE_CHARS = 2000
# Fixed text: the provider's own error message is never passed on, so no key text can leak.
LLM_AUTH_FAILED = {"code": "LLM_AUTH_FAILED", "message": "Genie's model key was rejected. Try again later."}
INTERNAL_ERROR = {"code": "INTERNAL_ERROR", "message": "Something went wrong."}
STREAM_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_MESSAGE_CHARS)]
    # Omit to start a new chat (fresh chat allergies and request limits).
    conversation_id: UUID | None = None
    # One of the user's saved addresses, used for this turn's search, cart and preview.
    # Omit to use the earliest saved address.
    address_id: UUID | None = None


class ChatResponse(BaseModel):
    conversation_id: UUID
    reply: str
    events: list[dict] = Field(default_factory=list)
    usage: dict[str, int] = Field(default_factory=dict)


class ApproveRequest(BaseModel):
    """The Confirm button. Only the ticked warnings box: never an ID or an amount."""
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    acknowledge_warnings: bool = False


class NewConversation(BaseModel):
    conversation_id: UUID


class ReviewRequest(BaseModel):
    """The Review order button. Optionally one of the user's saved addresses; never an ID or an amount."""
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    address_id: UUID | None = None


def mcp_base(settings: Settings) -> str:
    url = settings.mcp_server_url.rstrip("/")
    return url[: -len("/mcp")] if url.endswith("/mcp") else url


async def authenticate(token: str, settings: Settings, address_id: UUID | None = None) -> ChatUser:
    def resolve():
        # A short session: none is held open while the agent calls /mcp.
        with database.get_session_factory()() as session:
            user_id = resolve_current_user(token, session, settings).id
            if address_id is not None:
                catalogue.require_owned_address(session, user_id, address_id)
            return user_id
    return ChatUser(user_id=await run_in_threadpool(resolve), token=token)


def connector(app, settings: Settings, address_id: UUID | None = None):
    def in_process_client(headers=None, timeout=None, auth=None):
        # The public MCP URL keeps the Host header inside MCP_ALLOWED_HOSTS.
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), headers=headers, timeout=timeout, auth=auth)

    async def connect(user_token: str, conversation_id: UUID) -> GenieTools:
        return await GenieTools.connect(mcp_base(settings), user_token, settings, conversation_id,
                                        address_id=address_id, httpx_client_factory=in_process_client)
    return connect


def turn_error(error: Exception) -> dict | None:
    """The {code, message} for a known model-provider failure, else None. Same codes on both routes."""
    if isinstance(error, RateLimitExceeded):
        return {"code": "LLM_RATE_LIMITED", "message": str(error)}
    if isinstance(error, ProviderUnavailable):
        return {"code": "LLM_UNAVAILABLE", "message": str(error)}
    if isinstance(error, ProviderAuthFailed):
        return dict(LLM_AUTH_FAILED)
    return None


async def prepare_turn(data: ChatRequest, request: Request, token: str, settings: Settings):
    """Everything checked before a turn runs: the token, the address and the model settings."""
    user = await authenticate(token, settings, data.address_id)
    recorder = TokenUsageRecorder()
    factory = getattr(request.app.state, "chat_model_factory", None)
    try:
        model = factory(callbacks=[recorder]) if factory else build_chat_model(settings, callbacks=[recorder])
    except LLMConfigurationError as error:
        raise HTTPException(status_code=503, detail={"code": "LLM_NOT_CONFIGURED", "message": str(error)}) from None
    return user, model, recorder, connector(request.app, settings, data.address_id)


def usage_of(recorder: TokenUsageRecorder) -> dict[str, int]:
    return {"input_tokens": recorder.input_tokens, "output_tokens": recorder.output_tokens,
            "model_calls": len(recorder.calls)}


@router.post("/conversations", status_code=201, response_model=NewConversation)
async def new_conversation(token: str = Depends(require_bearer_token),
                           settings: Settings = Depends(get_auth_settings)) -> NewConversation:
    """A new, empty conversation for the signed-in user. No model call and no messages.

    Its id works with /api/chat, /api/chat/stream, /review, /approve and /decline.
    Unlike a chat turn sent without a conversation_id, this does not reset the cart's
    request limits.
    """
    def create():
        with database.get_session_factory()() as session:
            conversation_id = conversations.start_conversation(session, token, settings)
            session.commit()
            return conversation_id
    return NewConversation(conversation_id=await run_in_threadpool(create))


@router.post("/chat", response_model=ChatResponse)
async def chat(data: ChatRequest, request: Request, token: str = Depends(require_bearer_token),
               settings: Settings = Depends(get_auth_settings)) -> ChatResponse:
    user, model, recorder, connect = await prepare_turn(data, request, token, settings)
    events = []
    try:
        async for event in run_turn(user, data.conversation_id, data.message,
                                    settings=settings, model=model, connect=connect):
            events.append(event)
    except (RateLimitExceeded, ProviderUnavailable, ProviderAuthFailed) as error:
        raise HTTPException(status_code=503, detail=turn_error(error)) from None
    final = events[-1]
    return ChatResponse(conversation_id=final["conversation_id"], reply=final["content"], events=events,
                        usage=usage_of(recorder))


def sse(event_type: str, payload: dict) -> str:
    # json.dumps escapes newlines, so each payload is exactly one data line.
    return f"event: {event_type}\ndata: {json.dumps(jsonable_encoder(payload))}\n\n"


# Turns still running after their client left. Holding the task here keeps it alive
# until it finishes; it removes itself when done.
_running_turns: set[asyncio.Task] = set()


@router.post("/chat/stream")
async def chat_stream(data: ChatRequest, request: Request, token: str = Depends(require_bearer_token),
                      settings: Settings = Depends(get_auth_settings)) -> StreamingResponse:
    """The same turn as POST /api/chat, sent as server-sent events.

    `event: <type>` / `data: <json>` for each run_turn event, in run_turn's order, then
    `event: done` with {conversation_id, usage}. A `: heartbeat` comment goes out every
    CHAT_STREAM_HEARTBEAT_SECONDS while Genie works. Errors before the first event
    (token, body, address, model settings, conversation ownership) are plain HTTP
    errors with the same bodies as /api/chat. Later failures are one `event: error`
    with {code, message}, and the stream ends.

    Disconnects: the turn runs in its own task, not in the response. If the client
    goes away mid-turn, the task keeps going and finishes exactly as a JSON turn would:
    the tool calls it makes, the stored pending approval and the reply are all saved
    by run_turn as usual, and the client sees them on its next request. Nothing is
    cut off half-way, because the response never cancels the turn. A turn that fails
    on its own saves what any failed /api/chat turn saves (see run_turn).
    """
    user, model, recorder, connect = await prepare_turn(data, request, token, settings)
    queue: asyncio.Queue = asyncio.Queue()

    async def work():
        try:
            async for event in run_turn(user, data.conversation_id, data.message,
                                        settings=settings, model=model, connect=connect):
                await queue.put(("event", event))
            await queue.put(("end", None))
        except Exception as error:  # Handed to the response; nothing escapes the task.
            await queue.put(("error", error))

    task = asyncio.create_task(work())
    _running_turns.add(task)
    task.add_done_callback(_running_turns.discard)

    # The first event (conversation) comes after the ownership checks, so a missing or
    # foreign conversation is still a normal HTTP error here.
    kind, first = await queue.get()
    if kind == "error":
        known = turn_error(first)
        if known is not None:
            raise HTTPException(status_code=503, detail=known)
        raise first  # HTTPException and CatalogueError keep their usual bodies; others become INTERNAL_ERROR.

    heartbeat = settings.chat_stream_heartbeat_seconds

    async def body():
        yield sse(first["type"], first)
        conversation_id = first.get("conversation_id")
        while True:
            try:
                kind, value = await asyncio.wait_for(queue.get(), timeout=heartbeat)
            except asyncio.TimeoutError:
                yield ": heartbeat\n\n"
                continue
            if kind == "event":
                conversation_id = value.get("conversation_id", conversation_id)
                yield sse(value["type"], value)
            elif kind == "end":
                yield sse("done", {"conversation_id": conversation_id, "usage": usage_of(recorder)})
                return
            else:
                detail = turn_error(value)
                if detail is None:
                    # The traceback stays in the server log; the client gets a fixed message.
                    logger.error("Chat stream turn failed", exc_info=value)
                    detail = dict(INTERNAL_ERROR)
                yield sse("error", detail)
                return

    return StreamingResponse(body(), media_type="text/event-stream", headers=STREAM_HEADERS)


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


@router.post("/chat/{conversation_id}/review", response_model=ChatResponse)
async def review(conversation_id: UUID, data: ReviewRequest | None = None, token: str = Depends(require_bearer_token),
                 settings: Settings = Depends(get_auth_settings)) -> ChatResponse:
    """The Review order button: a fresh preview of the current cart as the pending approval.

    No model call and nothing added to the chat history. Confirm still goes through
    /approve. Preview rejections keep their codes and HTTP statuses.
    """
    address_id = (data or ReviewRequest()).address_id
    user = await authenticate(token, settings, address_id)
    reply, events = await flow.review(user, conversation_id, settings=settings, address_id=address_id)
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
