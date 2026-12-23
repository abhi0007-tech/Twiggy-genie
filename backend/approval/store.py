"""The single pending approval on a conversation. Callers commit.

One slot per conversation: storing a new request replaces the old one. A request
is tied to the cart version it was made for, so any cart change voids it. Claiming
locks the conversation row and marks the request used before anything runs, so a
second "yes" or Confirm click can never run the same action twice.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.approval.rules import PROTECTED_ACTIONS
from backend.config import Settings
from backend.models import Cart, Conversation, OrderConfirmation
from backend.services.catalogue import CatalogueError
from backend.services.conversations import owned_conversation


APPROVAL_SECONDS = 5 * 60  # Same lifetime as an order preview.


class ApprovalError(CatalogueError):
    """NO_PENDING_APPROVAL, APPROVAL_EXPIRED, APPROVAL_USED or CART_CHANGED."""

    def __init__(self, code: str, message: str, pending: "Pending | None" = None):
        super().__init__(code, message, 409)
        self.pending = pending


@dataclass(frozen=True)
class Pending:
    conversation_id: UUID
    action: str
    payload: dict
    cart_version: int
    expires_at: datetime


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def current_cart_version(session: Session, user_id: UUID) -> int:
    cart = session.scalar(select(Cart).where(Cart.user_id == user_id).execution_options(populate_existing=True))
    return cart.version if cart is not None else 0


def _pending(conversation: Conversation) -> Pending | None:
    if conversation.pending_action is None:
        return None
    return Pending(conversation.id, conversation.pending_action, dict(conversation.pending_payload),
                   conversation.pending_cart_version, conversation.pending_expires_at)


def store_pending(session: Session, token: str, settings: Settings, conversation_id: UUID, action: str,
                  payload: dict, *, now: datetime | None = None) -> Pending:
    """Make this the conversation's only pending approval, replacing any earlier one."""
    if action not in PROTECTED_ACTIONS:
        raise CatalogueError("INVALID_ARGUMENTS", "Unknown protected action.", 422)
    conversation = owned_conversation(session, token, settings, conversation_id, lock=True)
    now = now or utc_now()
    if action == "place_order":
        confirmation = session.scalar(select(OrderConfirmation).where(
            OrderConfirmation.id == UUID(str(payload["confirmation_id"])),
            OrderConfirmation.user_id == conversation.user_id))
        if confirmation is None:
            raise CatalogueError("CONFIRMATION_NOT_FOUND", "Confirmation not found.")
        version, expires_at = confirmation.cart_version, confirmation.expires_at
    else:
        version, expires_at = current_cart_version(session, conversation.user_id), now + timedelta(
            seconds=APPROVAL_SECONDS)
    conversation.pending_action = action
    conversation.pending_payload = payload
    conversation.pending_cart_version = version
    conversation.pending_expires_at = expires_at
    conversation.pending_used_at = None
    session.flush()
    return _pending(conversation)


def read_pending(session: Session, token: str, settings: Settings, conversation_id: UUID) -> Pending | None:
    return _pending(owned_conversation(session, token, settings, conversation_id))


def clear_pending(session: Session, token: str, settings: Settings, conversation_id: UUID) -> None:
    conversation = owned_conversation(session, token, settings, conversation_id, lock=True)
    for field in ("pending_action", "pending_payload", "pending_cart_version", "pending_expires_at",
                  "pending_used_at"):
        setattr(conversation, field, None)
    session.flush()


def check(session: Session, token: str, settings: Settings, conversation_id: UUID, *, claim: bool,
          now: datetime | None = None) -> Pending:
    """Return the usable pending approval, or raise ApprovalError.

    An expired request or one made for an older cart is removed. With claim=True the
    request is marked used before the caller runs the action.
    """
    conversation = owned_conversation(session, token, settings, conversation_id, lock=True)
    pending = _pending(conversation)
    now = now or utc_now()
    if pending is None:
        raise ApprovalError("NO_PENDING_APPROVAL", "Nothing is waiting for approval.")
    if conversation.pending_used_at is not None:
        raise ApprovalError("APPROVAL_USED", "This approval was already used.", pending)
    if now >= pending.expires_at:
        clear_pending(session, token, settings, conversation_id)
        raise ApprovalError("APPROVAL_EXPIRED", "This approval expired.", pending)
    if current_cart_version(session, conversation.user_id) != pending.cart_version:
        clear_pending(session, token, settings, conversation_id)
        raise ApprovalError("CART_CHANGED", "The cart changed after this was requested.", pending)
    if claim:
        conversation.pending_used_at = now
        session.flush()
    return pending


def mark_warnings_shown(session: Session, token: str, settings: Settings, conversation_id: UUID) -> None:
    """The first approval of a preview with warnings only shows them; record that it did."""
    conversation = owned_conversation(session, token, settings, conversation_id, lock=True)
    conversation.pending_payload = {**conversation.pending_payload, "warnings_shown": True}
    session.flush()
