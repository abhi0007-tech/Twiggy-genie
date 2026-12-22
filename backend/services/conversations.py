"""Token-scoped conversations and their chat allergies. Callers commit.

Chat allergies only ever add restrictions: there is deliberately no function that
removes one. The catalogue, cart and checkout services apply them whenever a
caller names the conversation.
"""
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.auth import resolve_current_user
from backend.config import Settings
from backend.guardrails import normalize_allergens
from backend.models import Conversation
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
