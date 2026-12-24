"""What happens after the user approves or declines. Application code only; no model.

The protected action comes only from the conversation's stored pending approval:
the client never sends an ID or amount, and the model never runs these actions.
Every action still goes through the services, which recheck everything.
"""
from collections.abc import Callable
from typing import Any
from uuid import UUID

from starlette.concurrency import run_in_threadpool

from backend import database
from backend.agent.tools import GenieTools, ProtectedActions, call_mcp
from backend.approval import store
from backend.approval.rules import describe, error_words, warning_lines
from backend.config import Settings
from backend.schemas.checkout import OrderPreview
from backend.services import checkout, conversations
from backend.services.catalogue import CatalogueError


async def in_session(work: Callable[[Any], Any]):
    def run():
        with database.get_session_factory()() as session:
            result = work(session)
            session.commit()
            return result
    return await run_in_threadpool(run)


def order_payload(preview: dict) -> dict:
    return {
        "confirmation_id": str(preview["confirmation_id"]), "total": str(preview["total"]),
        "delivery_minutes": preview["delivery_minutes"], "expires_at": str(preview["expires_at"]),
        "warning_codes": list(preview["warning_codes"]),
        "items": [{"name": i["name"], "quantity": i["quantity"], "line_total": str(i["line_total"])}
                  for i in preview["items"]],
        "unverified_dishes": [i["name"] for i in preview["items"] if i["safety"]["status"] == "unverified"],
    }


def approval_event(pending: store.Pending) -> dict:
    payload = pending.payload
    event = {"type": "approval_request", "action": pending.action, "summary": describe(pending.action, payload),
             "expires_at": pending.expires_at.isoformat()}
    if pending.action == "place_order":
        # The confirmation id stays server-side: Confirm runs the stored pending approval,
        # so the client never needs it and never sends it.
        event.update({key: payload[key] for key in ("total", "delivery_minutes", "warning_codes", "items")})
        event.update({key: payload.get(key) for key in ("restaurant_name", "address", "limits")})
        event["warnings"] = warning_lines(payload)
        event["needs_acknowledgement"] = bool(payload["warning_codes"])
    return event


async def ready_preview(genie: GenieTools) -> dict | None:
    """A fresh order preview when the cart has items and none is blocked."""
    ok, cart, _ = await call_mcp(genie._mcp["view_cart"], {})
    items = (cart.get("data") or {}).get("items", []) if ok else []
    if not items or any(item["safety"]["status"] == "blocked" for item in items):
        return None
    ok, result, _ = await call_mcp(genie._mcp["preview_order"], {"request": {}})
    return result.get("data") if ok else None


async def request_order(user, conversation_id: UUID, settings: Settings, preview: dict) -> dict:
    """Store an order preview as the pending approval and return its event.

    The restaurant, address and limits come from the confirmation's own snapshots."""
    def store_it(session):
        details = checkout.confirmation_details(session, user.token, settings, preview["confirmation_id"])
        return store.store_pending(session, user.token, settings, conversation_id, "place_order",
                                   {**order_payload(preview), **details})
    return approval_event(await in_session(store_it))


REVIEW_READY = "Here is your order to review. Press Confirm to place it, or Decline to leave it."


async def review(user, conversation_id: UUID, *, settings: Settings, address_id: UUID | None = None
                 ) -> tuple[str, list[dict]]:
    """The Review order button: preview the current cart and make it the pending approval.

    No model call. The same checkout preview the preview_order tool runs, with this
    conversation's allergies and the cart's limits; a rejection is raised as its
    CartError (code and HTTP status) and nothing is stored. Never places an order.
    """
    def preview_cart(session):
        conversations.owned_conversation(session, user.token, settings, conversation_id)
        request = {"address_id": address_id} if address_id is not None else {}
        result = checkout.preview_order(session, user.token, settings, request, conversation_id=conversation_id)
        return OrderPreview.model_validate(result).model_dump(mode="json")

    preview = await in_session(preview_cart)
    return REVIEW_READY, [await request_order(user, conversation_id, settings, preview)]


async def _new_preview(user, conversation_id, settings, genie) -> tuple[str, list[dict]]:
    preview = await ready_preview(genie)
    if preview is None:
        return " Ask me for a new preview when your cart is ready.", []
    event = await request_order(user, conversation_id, settings, preview)
    return (f" Here is a new preview: {event['summary']} Reply yes or press Confirm to place it.", [event])


async def _stale(error: store.ApprovalError, user, conversation_id, settings, genie) -> tuple[str, list[dict]]:
    action = error.pending.action if error.pending else None
    reply = {
        "NO_PENDING_APPROVAL": "Nothing is waiting for your approval right now.",
        "APPROVAL_USED": "That was already approved, so I didn't do it again.",
        "APPROVAL_EXPIRED": "That approval expired after 5 minutes, so nothing was done.",
        "CART_CHANGED": "Your cart changed after that was prepared, so nothing was done.",
    }[error.code]
    events = [{"type": "approval_invalid", "code": error.code, "action": action}]
    if action == "place_order" and error.code in {"APPROVAL_EXPIRED", "CART_CHANGED"}:
        more, new = await _new_preview(user, conversation_id, settings, genie)
        reply, events = reply + more, events + new
    return reply, events


async def approve(user, conversation_id: UUID, *, settings: Settings, connect, acknowledge: bool = False
                  ) -> tuple[str, list[dict]]:
    """Run the stored pending action after an exact yes or the Confirm button.

    `acknowledge` is the ticked warnings box. Without it, a preview with warnings
    needs a second approval after the warnings are shown.
    """
    genie: GenieTools = await connect(user.token, conversation_id)
    try:
        pending = await in_session(lambda s: store.check(s, user.token, settings, conversation_id, claim=False))
    except store.ApprovalError as error:
        return await _stale(error, user, conversation_id, settings, genie)

    if (pending.action == "place_order" and pending.payload["warning_codes"] and not acknowledge
            and not pending.payload.get("warnings_shown")):
        await in_session(lambda s: store.mark_warnings_shown(s, user.token, settings, conversation_id))
        lines = warning_lines(pending.payload)
        reply = ("Before I place it, please check:\n" + "\n".join(f"- {line}" for line in lines)
                 + "\nReply yes again, or tick the box and press Confirm, to accept these and place the order.")
        return reply, [{"type": "warnings", "codes": pending.payload["warning_codes"], "lines": lines},
                       approval_event(pending)]

    try:
        pending = await in_session(lambda s: store.check(s, user.token, settings, conversation_id, claim=True))
    except store.ApprovalError as error:
        return await _stale(error, user, conversation_id, settings, genie)
    protected = ProtectedActions(genie._mcp, token=user.token, settings=settings)
    reply, events = await _execute(pending, protected, user, settings)
    await in_session(lambda s: store.clear_pending(s, user.token, settings, conversation_id))
    if pending.action == "place_order" and events[0]["type"] == "action_failed" and events[0]["code"] in {
            "CART_CHANGED", "CONFIRMATION_EXPIRED", "CONFIRMATION_USED"}:
        more, new = await _new_preview(user, conversation_id, settings, genie)
        reply, events = reply + more, events + new
    return reply, events


def _failed(action: str, code: str | None, what: str) -> tuple[str, list[dict]]:
    kept = " Your cart and limits are unchanged." if action == "place_order" else ""
    return (f"I couldn't {what} because {error_words(code)}.{kept}",
            [{"type": "action_failed", "action": action, "code": code}])


async def _execute(pending: store.Pending, protected: ProtectedActions, user, settings) -> tuple[str, list[dict]]:
    payload = pending.payload
    if pending.action == "place_order":
        # The stored confirmation and the stored warning codes, never anything from the client.
        result = await protected.place_order(payload["confirmation_id"], payload["warning_codes"])
        if "data" not in result:
            return _failed("place_order", (result.get("error") or {}).get("code"), "place the order")
        order = result["data"]
        return (f"Your order is placed. Order {order['order_id']}, total Rs {order['total']}, arriving in about "
                f"{round(float(order['delivery_minutes']))} minutes.",
                [{"type": "order_placed", **order, "items": payload["items"],
                  **{key: payload.get(key) for key in ("restaurant_name", "address")}}])
    if pending.action == "cancel_order":
        result = await protected.cancel_order(payload["order_id"])
        if "data" not in result:
            return _failed("cancel_order", (result.get("error") or {}).get("code"), "cancel the order")
        return f"Order {payload['order_id']} is cancelled.", [{"type": "action_done", "action": "cancel_order",
                                                               "order_id": payload["order_id"]}]
    try:
        if pending.action == "clear_cart":
            await protected.clear_cart()
            return "Your cart is empty now, and its request limits are removed.", [
                {"type": "action_done", "action": "clear_cart"}]
        if pending.action == "relax_limits":
            cart = await protected.relax_limits(payload["changes"])
            return f"Done. {describe('relax_limits', payload)}", [
                {"type": "action_done", "action": "relax_limits",
                 "budget_limit": None if cart.budget_limit is None else str(cart.budget_limit),
                 "eta_limit_minutes": cart.eta_limit_minutes}]
        if pending.action == "save_allergy_to_profile":
            allergens = await in_session(lambda s: conversations.save_allergy_to_profile(
                s, user.token, settings, payload["allergen"]))
            return f"Saved '{payload['allergen']}' to your profile allergies.", [
                {"type": "action_done", "action": "save_allergy_to_profile", "allergens": allergens}]
    except CatalogueError as error:
        return _failed(pending.action, error.code, "make that change")
    raise ValueError("Unknown protected action.")


async def decline(user, conversation_id: UUID, *, settings: Settings) -> tuple[str, list[dict]]:
    """The Decline button: drop the stored pending approval. Nothing else changes."""
    def drop(session):
        pending = store.read_pending(session, user.token, settings, conversation_id)
        if pending is not None:
            store.clear_pending(session, user.token, settings, conversation_id)
        return pending

    pending = await in_session(drop)
    if pending is None:
        return "Nothing is waiting for your approval right now.", [
            {"type": "approval_invalid", "code": "NO_PENDING_APPROVAL", "action": None}]
    what = "placed the order" if pending.action == "place_order" else "made that change"
    return f"Okay, I haven't {what}. Nothing else changed.", [{"type": "declined", "action": pending.action}]


async def save_exchange(user, conversation_id: UUID, settings: Settings, user_text: str | None, reply: str):
    def save(session):
        if user_text is not None:
            conversations.save_message(session, user.token, settings, conversation_id, "user", user_text)
        conversations.save_message(session, user.token, settings, conversation_id, "assistant", reply)
    await in_session(save)
