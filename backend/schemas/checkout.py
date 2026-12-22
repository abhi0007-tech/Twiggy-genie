from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from backend.schemas.cart import CartItemRead


class PreviewOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, revalidate_instances="always")

    address_id: UUID | None = None


PreviewWarning = Literal["OVER_DEFAULT_BUDGET", "HIGH_VALUE", "ALLERGEN_UNVERIFIED"]


class OrderPreview(BaseModel):
    confirmation_id: UUID
    expires_at: AwareDatetime
    items: list[CartItemRead]
    total: Decimal
    delivery_minutes: float
    warning_codes: list[PreviewWarning] = Field(default_factory=list)


class PlaceOrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, revalidate_instances="always")

    confirmation_id: UUID
    acknowledged_warnings: list[PreviewWarning]


class OrderPlaced(BaseModel):
    order_id: UUID
    status: Literal["PLACED"]
    total: Decimal
    delivery_minutes: float
