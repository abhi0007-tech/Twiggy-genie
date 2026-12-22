from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.guardrails import Eligibility
from backend.schemas.profile import Budget, DatasetCity


Quantity = Annotated[int, Field(strict=True, gt=0, le=2147483647)]
Minutes = Annotated[int, Field(strict=True, gt=0, le=2147483647)]
DishID = Annotated[str, Field(strict=True, min_length=1, max_length=32, pattern=r"\S")]


class CartLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, revalidate_instances="always")

    budget_limit: Budget | None = None
    eta_limit_minutes: Minutes | None = None


class UpdateCartConstraints(CartLimits):
    @model_validator(mode="after")
    def require_a_limit(self):
        if self.budget_limit is None and self.eta_limit_minutes is None:
            raise ValueError("Supply a budget or delivery-time limit.")
        return self


class RelaxCartLimits(CartLimits):
    """Application-only, after the user approved: a set field raises it; null removes it."""

    @model_validator(mode="after")
    def require_a_change(self):
        if not self.model_fields_set:
            raise ValueError("Name the budget or delivery-time limit to change.")
        return self


class AddCartItem(CartLimits):
    dish_id: DishID
    quantity: Quantity


class UpdateCartItem(AddCartItem):
    pass


class ReplaceCartItem(CartLimits):
    dish_id: DishID
    replacement_dish_id: DishID
    # Omission preserves the replaced item's quantity.
    quantity: Quantity | None = None


class RemoveCartItem(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, revalidate_instances="always")
    dish_id: DishID


class CartItemRead(BaseModel):
    dish_id: str
    restaurant_id: str
    name: str
    quantity: int
    unit_price: Decimal
    line_total: Decimal
    prep_minutes: int
    safety: Eligibility


class CartRead(BaseModel):
    id: UUID | None = None
    restaurant_id: str | None = None
    version: int = 0
    address_id: UUID | None = None
    city: DatasetCity | None = None
    budget_limit: Decimal | None = None
    budget_source: Literal["profile", "request"] | None = None
    budget_strict: bool = False
    eta_limit_minutes: int | None = None
    eta_source: Literal["request"] | None = None
    items: list[CartItemRead] = Field(default_factory=list)
    total: Decimal = Decimal("0.00")
    delivery_minutes: float = 0
    warning_codes: list[str] = Field(default_factory=list)
