import asyncio
import json
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from backend.auth import get_auth_settings, require_bearer_token
from backend.config import Settings
from backend.database import get_session_factory
from backend.schemas.orders import CancelOrderBody, OrderDetailRead, OrderRead, OrderRequest
from backend.services.catalogue import CatalogueError
from backend.services.orders import OrderService
from backend.simulator.orders import TERMINAL_STATUSES, next_status_at


router = APIRouter(prefix="/api/orders", tags=["orders"])
POLL_SECONDS = 1
LIST_LIMIT = 20


def in_session(token: str, settings: Settings, work):
    """One short session per request; catch-up writes from the simulator are committed."""
    with get_session_factory()() as session:
        result = work(OrderService(session, token, settings))
        session.commit()
        return result


@router.get("", response_model=list[OrderDetailRead])
def list_orders(active: bool = False, token: str = Depends(require_bearer_token),
                settings: Settings = Depends(get_auth_settings)) -> list[OrderDetailRead]:
    """The signed-in user's orders, newest first, at most 20. active=true: not delivered or cancelled."""
    return in_session(token, settings, lambda orders: orders.order_details(active=active, limit=LIST_LIMIT))


@router.get("/{order_id}", response_model=OrderDetailRead)
def get_order(order_id: UUID, token: str = Depends(require_bearer_token),
              settings: Settings = Depends(get_auth_settings)) -> OrderDetailRead:
    return in_session(token, settings, lambda orders: orders.order_detail(OrderRequest(order_id=order_id)))


@router.post("/{order_id}/cancel", response_model=OrderDetailRead)
def cancel_order(order_id: UUID, data: CancelOrderBody, token: str = Depends(require_bearer_token),
                 settings: Settings = Depends(get_auth_settings)) -> OrderDetailRead:
    """The user's own Cancel button, with {"confirm": true}. Not reachable by the agent,
    which has no REST access; the order service applies the usual cancel rules."""
    return in_session(token, settings,
                      lambda orders: orders.cancel_order_detail(OrderRequest(order_id=order_id)))


def read_order(token: str, settings: Settings, order_id: UUID) -> OrderRead:
    # Close the session before sending bytes or waiting for another poll.
    with get_session_factory()() as session:
        result = OrderService(session, token, settings).track_order(OrderRequest(order_id=order_id))
        session.commit()
        return result


@router.get("/{order_id}/events")
def order_events(order_id: UUID, request: Request, token: str = Depends(require_bearer_token),
                 settings: Settings = Depends(get_auth_settings)) -> StreamingResponse:
    # Authenticate and establish ownership before sending HTTP 200 headers.
    first = read_order(token, settings, order_id)

    async def events():
        current = first
        seen = set()
        while not await request.is_disconnected():
            for entry in current.history:
                if entry.id not in seen:
                    seen.add(entry.id)
                    payload = entry.model_dump(mode="json")
                    # From this event's own status, so a replayed event is always identical:
                    # when the stage after it is due. The newest event's value is the order's
                    # next_status_at; DELIVERED and CANCELLED give None.
                    upcoming = next_status_at(current.placed_at, entry.status)
                    payload.update(order_id=str(current.order_id),
                                   estimated_delivery_at=current.estimated_delivery_at.isoformat(),
                                   next_status_at=upcoming.isoformat() if upcoming else None)
                    yield f"id: {entry.id}\nevent: status\ndata: {json.dumps(payload)}\n\n"
            if current.status in TERMINAL_STATUSES:
                return
            yield ": keep-alive\n\n"
            await asyncio.sleep(POLL_SECONDS)
            try:
                current = await run_in_threadpool(read_order, token, settings, order_id)
            except (HTTPException, CatalogueError):
                # Auth/ownership is checked on every poll; stop if it is lost.
                return

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
