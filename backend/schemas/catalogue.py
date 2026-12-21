from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from backend.guardrails import Eligibility
from backend.schemas.profile import Budget, DatasetCity


SearchText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class MenuQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    address_id: UUID | None = None


class SearchFilters(MenuQuery):
    text: SearchText | None = None
    cuisine: SearchText | None = None
    veg: bool = False
    max_price: Budget | None = None
    min_rating: Decimal | None = Field(default=None, ge=0, le=5, allow_inf_nan=False)
    spice_min: int = Field(default=0, ge=0, le=5)
    spice_max: int = Field(default=5, ge=0, le=5)
    max_delivery_minutes: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    limit: int = Field(default=20, ge=1, le=100)

    @model_validator(mode="after")
    def ordered_spice_range(self):
        if self.spice_min > self.spice_max:
            raise ValueError("spice_min must not exceed spice_max.")
        return self


class RestaurantRead(BaseModel):
    id: str
    name: str
    city: DatasetCity
    cuisine: str
    rating: Decimal
    is_open: bool


class DishRead(BaseModel):
    id: str
    name: str
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    allergens: list[str]
    spice_level: int
    price: Decimal
    prep_minutes: int
    delivery_minutes: float
    safety: Eligibility


class SearchDishRead(DishRead):
    restaurant: RestaurantRead


class SearchResponse(BaseModel):
    address_id: UUID
    city: DatasetCity
    items: list[SearchDishRead]


class MenuResponse(BaseModel):
    address_id: UUID
    restaurant: RestaurantRead
    items: list[DishRead]
