from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base
from backend.models.common import Timestamps


class Conversation(Timestamps, Base):
    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint("pending_cart_version >= 0", name="ck_conversations_pending_version"),
        CheckConstraint(
            "(pending_action IS NULL AND pending_payload IS NULL AND pending_cart_version IS NULL "
            "AND pending_expires_at IS NULL AND pending_used_at IS NULL) OR "
            "(pending_action IS NOT NULL AND pending_payload IS NOT NULL "
            "AND pending_cart_version IS NOT NULL AND pending_expires_at IS NOT NULL)",
            name="ck_conversations_pending_complete",
        ),
        CheckConstraint(
            "pending_payload IS NULL OR jsonb_typeof(pending_payload) = 'object'",
            name="ck_conversations_pending_payload",
        ),
        CheckConstraint(
            "pending_used_at IS NULL OR (pending_used_at >= created_at AND pending_used_at <= pending_expires_at)",
            name="ck_conversations_pending_used",
        ),
        Index("ix_conversations_user_created", "user_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    chat_allergies: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'::text[]"))
    # One approval slot per conversation, including consumed/expired state.
    pending_action: Mapped[str | None] = mapped_column(String(64))
    pending_payload: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    pending_cart_version: Mapped[int | None] = mapped_column(Integer)
    pending_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pending_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint("role IN ('system', 'user', 'assistant', 'tool')", name="ck_messages_role"),
        Index("ix_messages_conversation_created", "conversation_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    conversation_id: Mapped[UUID] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    tool_call_id: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
