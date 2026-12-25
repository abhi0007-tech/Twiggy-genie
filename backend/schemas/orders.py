from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict


OrderStatus = Literal["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"]


class OrderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, revalidate_instances="always")

    order_id: UUID


class OrderHistoryRead(BaseModel):
    id: UUID
    status: OrderStatus
    created_at: AwareDatetime


class OrderRead(BaseModel):
    order_id: UUID
    restaurant_id: str
    restaurant_name: str
    placed_at: AwareDatetime
    total: Decimal
    status: OrderStatus
    estimated_delivery_at: AwareDatetime
    history: list[OrderHistoryRead]


class OrdersRead(BaseModel):
    orders: list[OrderRead]


# REST views for the signed-in user (GET /api/orders, /api/orders/{id}, cancel).
# Separate from OrderRead, which the MCP tools return and whose schema must not change.

class OrderLineRead(BaseModel):
    dish_id: str
    name: str
    quantity: int
    line_total: Decimal


class OrderAddressRead(BaseModel):
    label: str | None = None
    address_line: str | None = None
    city: str | None = None


class OrderStatusRead(BaseModel):
    status: OrderStatus
    created_at: AwareDatetime


class OrderDetailRead(BaseModel):
    id: UUID
    status: OrderStatus
    restaurant_name: str
    items: list[OrderLineRead]
    total: Decimal
    address: OrderAddressRead
    placed_at: AwareDatetime
    estimated_delivery_at: AwareDatetime
    next_status_at: AwareDatetime | None
    status_history: list[OrderStatusRead]


class CancelOrderBody(BaseModel):
    """The user's own Cancel button: an explicit confirm, nothing else."""
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    confirm: Literal[True]
