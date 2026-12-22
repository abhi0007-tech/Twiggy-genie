from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Integer,
    Numeric, String, Text, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base
from backend.models.common import Timestamps


class Cart(Timestamps, Base):
    __tablename__ = "carts"
    __table_args__ = (
        UniqueConstraint("user_id", name="uq_carts_user"),
        UniqueConstraint("id", "user_id", name="uq_carts_id_user"),
        UniqueConstraint("id", "restaurant_id", name="uq_carts_id_restaurant"),
        CheckConstraint("version >= 0", name="ck_carts_version"),
        CheckConstraint("budget_limit >= 0", name="ck_carts_budget"),
        CheckConstraint(
            "(budget_limit IS NULL AND budget_source IS NULL AND NOT budget_strict) OR "
            "(budget_limit IS NOT NULL AND budget_source IS NOT NULL AND "
            "((budget_source = 'profile' AND NOT budget_strict) OR "
            "(budget_source = 'request' AND budget_strict)))",
            name="ck_carts_budget_policy",
        ),
        CheckConstraint("eta_limit_minutes > 0", name="ck_carts_eta"),
        CheckConstraint(
            "(eta_limit_minutes IS NULL AND eta_source IS NULL) OR "
            "(eta_limit_minutes IS NOT NULL AND eta_source IS NOT NULL AND eta_source = 'request')",
            name="ck_carts_eta_source",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    restaurant_id: Mapped[str | None] = mapped_column(ForeignKey("restaurants.id", ondelete="RESTRICT"))
    version: Mapped[int] = mapped_column(Integer, server_default="0")
    # Limits live on the cart, independently of whether cart_items is empty.
    budget_limit: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    budget_source: Mapped[str | None] = mapped_column(String(16))
    budget_strict: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    eta_limit_minutes: Mapped[int | None] = mapped_column(Integer)
    eta_source: Mapped[str | None] = mapped_column(String(16))


class CartItem(Timestamps, Base):
    __tablename__ = "cart_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["cart_id", "restaurant_id"], ["carts.id", "carts.restaurant_id"],
            name="fk_cart_items_cart_restaurant", ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["dish_id", "restaurant_id"], ["dishes.id", "dishes.restaurant_id"],
            name="fk_cart_items_dish_restaurant", ondelete="RESTRICT",
        ),
        CheckConstraint("quantity > 0", name="ck_cart_items_quantity"),
    )

    cart_id: Mapped[UUID] = mapped_column(primary_key=True)
    dish_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(String(32))
    quantity: Mapped[int] = mapped_column(Integer)


class OrderConfirmation(Base):
    __tablename__ = "order_confirmations"
    __table_args__ = (
        UniqueConstraint("id", "user_id", name="uq_confirmations_id_user"),
        ForeignKeyConstraint(
            ["cart_id", "user_id"], ["carts.id", "carts.user_id"],
            name="fk_confirmations_owned_cart", ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["address_id", "user_id"], ["addresses.id", "addresses.user_id"],
            name="fk_confirmations_owned_address", ondelete="RESTRICT",
        ),
        CheckConstraint("cart_version >= 0", name="ck_confirmations_version"),
        CheckConstraint("total_amount >= 0", name="ck_confirmations_total"),
        CheckConstraint("jsonb_typeof(items_snapshot) = 'array'", name="ck_confirmations_items"),
        CheckConstraint("jsonb_typeof(prices_snapshot) = 'object'", name="ck_confirmations_prices"),
        CheckConstraint("jsonb_typeof(address_snapshot) = 'object'", name="ck_confirmations_address"),
        CheckConstraint("jsonb_typeof(limits_snapshot) = 'object'", name="ck_confirmations_limits"),
        CheckConstraint("expires_at > created_at", name="ck_confirmations_expiry"),
        CheckConstraint(
            "used_at IS NULL OR (used_at >= created_at AND used_at <= expires_at)",
            name="ck_confirmations_used",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    cart_id: Mapped[UUID] = mapped_column()
    cart_version: Mapped[int] = mapped_column(Integer)
    address_id: Mapped[UUID] = mapped_column()
    items_snapshot: Mapped[list] = mapped_column(JSONB)
    prices_snapshot: Mapped[dict] = mapped_column(JSONB)
    address_snapshot: Mapped[dict] = mapped_column(JSONB)
    limits_snapshot: Mapped[dict] = mapped_column(JSONB)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    warning_codes: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'::text[]"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("CURRENT_TIMESTAMP + INTERVAL '5 minutes'")
    )
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
