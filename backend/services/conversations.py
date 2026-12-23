"""Token-scoped conversations and their chat allergies. Callers commit.

Chat allergies only ever add restrictions: there is deliberately no function that
removes one. The catalogue, cart and checkout services apply them whenever a
caller names the conversation.
"""
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.auth import resolve_current_user
from backend.config import Settings
from backend.guardrails import normalize_allergens
from backend.models import Conversation, Message, OrderConfirmation
from backend.services.catalogue import CatalogueError


MAX_ALLERGEN_LENGTH = 64


def start_conversation(session: Session, token: str, settings: Settings) -> UUID:
    user = resolve_current_user(token, session, settings)
    conversation = Conversation(user_id=user.id)
    session.add(conversation)
    session.flush()
    return conversation.id


def owned_conversation(session: Session, token: str, settings: Settings, conversation_id: UUID,
                       *, lock: bool = False) -> Conversation:
    user = resolve_current_user(token, session, settings)
    statement = select(Conversation).where(Conversation.id == conversation_id, Conversation.user_id == user.id)
    if lock:
        statement = statement.with_for_update()
    conversation = session.scalar(statement.execution_options(populate_existing=True))
    if conversation is None:
        raise CatalogueError("CONVERSATION_NOT_FOUND", "Conversation not found.")
    return conversation


def add_chat_allergy(session: Session, token: str, settings: Settings, conversation_id: UUID,
                     allergen: str) -> list[str]:
    """Add one allergen word to the owned conversation; return all chat allergies.

    The word is stored as said (trimmed, lower case), so unknown allergens such as
    sesame stay in force and make other dishes unverified, exactly like profile
    allergies. Adding an existing word changes nothing.
    """
    if not isinstance(allergen, str) or not allergen.strip() or len(allergen) > MAX_ALLERGEN_LENGTH:
        raise CatalogueError("INVALID_ARGUMENTS", "Name one allergen.", 422)
    word = " ".join(allergen.casefold().split())
    normalize_allergens([word])  # Same validation as profile allergens.
    conversation = owned_conversation(session, token, settings, conversation_id, lock=True)
    if word not in conversation.chat_allergies:
        conversation.chat_allergies = [*conversation.chat_allergies, word]
        session.flush()
    return list(conversation.chat_allergies)


def recent_messages(session: Session, token: str, settings: Settings, conversation_id: UUID,
                    limit: int) -> list[Message]:
    """The last `limit` user and assistant messages of an owned conversation, oldest first."""
    owned_conversation(session, token, settings, conversation_id)
    rows = session.scalars(select(Message).where(
        Message.conversation_id == conversation_id, Message.role.in_(("user", "assistant")),
    ).order_by(Message.created_at.desc(), Message.id.desc()).limit(limit)).all()
    return list(reversed(rows))


def save_message(session: Session, token: str, settings: Settings, conversation_id: UUID, role: str,
                 content: str, tool_call_id: str | None = None) -> Message:
    owned_conversation(session, token, settings, conversation_id)
    # Explicit, strictly increasing times: PostgreSQL now() is fixed within a transaction.
    latest = session.scalar(select(func.max(Message.created_at)).where(Message.conversation_id == conversation_id))
    created = datetime.now(timezone.utc)
    if latest is not None and created <= latest:
        created = latest + timedelta(microseconds=1)
    message = Message(conversation_id=conversation_id, role=role, content=content,
                      tool_call_id=tool_call_id[:128] if tool_call_id else None, created_at=created)
    session.add(message)
    session.flush()
    return message


def request_approval(session: Session, token: str, settings: Settings, conversation_id: UUID, action: str,
                     payload: dict, expires_at: datetime) -> Conversation:
    """Store the single pending approval for a conversation, replacing any earlier one.

    Only trusted application code reads it back after the user's Confirm or exact "yes".
    """
    conversation = owned_conversation(session, token, settings, conversation_id, lock=True)
    confirmation = session.scalar(select(OrderConfirmation).where(
        OrderConfirmation.id == UUID(str(payload["confirmation_id"])),
        OrderConfirmation.user_id == conversation.user_id))
    if confirmation is None:
        raise CatalogueError("CONFIRMATION_NOT_FOUND", "Confirmation not found.")
    conversation.pending_action = action
    conversation.pending_payload = payload
    conversation.pending_cart_version = confirmation.cart_version
    conversation.pending_expires_at = expires_at
    conversation.pending_used_at = None
    session.flush()
    return conversation


def reset_request_limits(session: Session, token: str, settings: Settings) -> None:
    """A new chat drops the cart's request limits (items stay; the soft profile budget returns)."""
    from backend.services.cart import CartService

    CartService(session, token, settings).reset_request_limits()
