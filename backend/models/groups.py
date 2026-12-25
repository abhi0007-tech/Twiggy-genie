"""Group orders: a shared draft that the host moves into their own cart.

These tables never feed checkout directly. Rules live in backend.services.groups.
"""
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, SmallInteger,
    String, UniqueConstraint, func,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base
from backend.models.common import Timestamps


GROUP_STATUS_CHECK = "status IN ('OPEN', 'MOVED', 'CLOSED')"


class Group(Timestamps, Base):
    __tablename__ = "groups"
    __table_args__ = (
        UniqueConstraint("code", name="uq_groups_code"),
        CheckConstraint(GROUP_STATUS_CHECK, name="ck_groups_status"),
        CheckConstraint("code ~ '^[A-Z0-9]{6}$'", name="ck_groups_code"),
        CheckConstraint("expires_at > created_at", name="ck_groups_expiry"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    host_user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    code: Mapped[str] = mapped_column(String(6))
    restaurant_id: Mapped[str | None] = mapped_column(ForeignKey("restaurants.id", ondelete="RESTRICT"))
    status: Mapped[str] = mapped_column(String(8), server_default="OPEN")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class GroupMember(Base):
    __tablename__ = "group_members"
    __table_args__ = (
        UniqueConstraint("group_id", "seat", name="uq_group_members_seat"),
        CheckConstraint("seat >= 1", name="ck_group_members_seat"),
        Index("ix_group_members_user", "user_id"),
    )

    group_id: Mapped[UUID] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True)
    # Join order: 1 is the host. Labels ("Host", "Guest 2") come from it; never from names or emails.
    seat: Mapped[int] = mapped_column(SmallInteger)
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GroupItem(Timestamps, Base):
    __tablename__ = "group_items"
    __table_args__ = (
        UniqueConstraint("group_id", "user_id", "dish_id", name="uq_group_items_member_dish"),
        # A line belongs to a current member; leaving the group removes their lines.
        ForeignKeyConstraint(["group_id", "user_id"], ["group_members.group_id", "group_members.user_id"],
                             name="fk_group_items_member", ondelete="CASCADE"),
        CheckConstraint("quantity BETWEEN 1 AND 20", name="ck_group_items_quantity"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    group_id: Mapped[UUID] = mapped_column(index=True)
    user_id: Mapped[UUID] = mapped_column()
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id", ondelete="RESTRICT"))
    quantity: Mapped[int] = mapped_column(Integer)
