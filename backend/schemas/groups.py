from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, StrictInt, StrictStr


class JoinGroupBody(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    code: StrictStr


class GroupQuantityBody(BaseModel):
    # Types only; GroupService checks the value (0 removes, 1 to 20 sets).
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    quantity: StrictInt


class GroupLineRead(BaseModel):
    dish_id: str
    name: str
    quantity: int
    line_total: Decimal
    blocked: bool
    blocked_reason: str | None = None


class GroupMemberRead(BaseModel):
    """A member as others see them: a label from join order, never a name or email."""
    label: str
    is_host: bool
    is_you: bool
    lines: list[GroupLineRead]
    subtotal: Decimal


class GroupRead(BaseModel):
    id: UUID
    status: Literal["OPEN", "MOVED", "CLOSED"]
    code: str
    restaurant_id: str | None
    restaurant_name: str | None
    expires_at: AwareDatetime
    members: list[GroupMemberRead]
    total: Decimal


class MovedLine(BaseModel):
    dish_id: str
    name: str
    quantity: int


class SkippedLine(BaseModel):
    dish_name: str
    reason: str


class MoveToCartRead(BaseModel):
    added: list[MovedLine]
    skipped: list[SkippedLine]
