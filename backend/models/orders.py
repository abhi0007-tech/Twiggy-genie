from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer,
    Numeric, String, Text, UniqueConstraint, func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base
from backend.models.common import Timestamps


ORDER_STATUS_CHECK = "status IN ('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')"


class Order(Timestamps, Base):
    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("confirmation_id", name="uq_orders_confirmation"),
        ForeignKeyConstraint(
            ["confirmation_id", "user_id"], ["order_confirmations.id", "order_confirmations.user_id"],
            name="fk_orders_owned_confirmation", ondelete="RESTRICT",
        ),
        CheckConstraint(ORDER_STATUS_CHECK, name="ck_orders_status"),
        CheckConstraint("total_amount >= 0", name="ck_orders_total"),
        CheckConstraint("jsonb_typeof(address_snapshot) = 'object'", name="ck_orders_address"),
        Index("ix_orders_user_created", "user_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    confirmation_id: Mapped[UUID] = mapped_column()
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id", ondelete="RESTRICT"))
    restaurant_name: Mapped[str] = mapped_column(Text)
    address_snapshot: Mapped[dict] = mapped_column(JSONB)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    status: Mapped[str] = mapped_column(String(24), server_default="PLACED")


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_order_items_quantity"),
        CheckConstraint("unit_price >= 0", name="ck_order_items_price"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    dish_id: Mapped[str | None] = mapped_column(ForeignKey("dishes.id", ondelete="SET NULL"))
    dish_id_snapshot: Mapped[str] = mapped_column(String(32))
    dish_name: Mapped[str] = mapped_column(Text)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    quantity: Mapped[int] = mapped_column(Integer)


class OrderStatusHistory(Base):
    __tablename__ = "order_status_history"
    __table_args__ = (
        CheckConstraint(ORDER_STATUS_CHECK, name="ck_order_history_status"),
        Index("ix_order_history_order_created", "order_id", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(24))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
