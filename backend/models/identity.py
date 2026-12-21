from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, ForeignKey, Numeric, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base
from backend.models.common import Timestamps


class User(Timestamps, Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    email: Mapped[str | None] = mapped_column(String(320), unique=True)
    # Hashes only; eval-token users have neither an email nor a password hash.
    password_hash: Mapped[str | None] = mapped_column(Text)


class UserProfile(Timestamps, Base):
    __tablename__ = "user_profiles"
    __table_args__ = (
        CheckConstraint("diet IN ('veg', 'jain', 'eggetarian', 'nonveg')", name="ck_profiles_diet"),
        CheckConstraint("default_budget >= 0", name="ck_profiles_budget"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    diet: Mapped[str] = mapped_column(String(16))
    # Unknown allergens are retained for future unverified-safety handling.
    allergens: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'::text[]"))
    default_budget: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))


class Address(Timestamps, Base):
    __tablename__ = "addresses"
    __table_args__ = (
        UniqueConstraint("id", "user_id", name="uq_addresses_id_user"),
        CheckConstraint("lat BETWEEN -90 AND 90", name="ck_addresses_lat"),
        CheckConstraint("lng BETWEEN -180 AND 180", name="ck_addresses_lng"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    label: Mapped[str] = mapped_column(String(100), server_default="Default")
    address_line: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str] = mapped_column(String(100))
    lat: Mapped[Decimal] = mapped_column(Numeric(9, 6))
    lng: Mapped[Decimal] = mapped_column(Numeric(9, 6))
