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
