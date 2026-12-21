from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


DatasetCity = Literal["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Pune", "Chennai"]
Latitude = Annotated[Decimal, Field(ge=-90, le=90, max_digits=9, decimal_places=6, allow_inf_nan=False)]
Longitude = Annotated[Decimal, Field(ge=-180, le=180, max_digits=9, decimal_places=6, allow_inf_nan=False)]
Allergen = Annotated[str, Field(strict=True, min_length=1, pattern=r"\S")]


class ProfileWrite(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    diet: Literal["veg", "jain", "eggetarian", "nonveg"]
    # Unknown tags remain valid: future guardrails must treat them as unverified.
    allergens: list[Allergen] = Field(default_factory=list)
    default_budget: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=2, allow_inf_nan=False)


class ProfileRead(ProfileWrite):
    model_config = ConfigDict(from_attributes=True)


class AddressWrite(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    label: str = Field(default="Default", min_length=1, max_length=100, pattern=r"\S")
    address_line: str | None = None
    city: DatasetCity
    lat: Latitude | None = None
    lng: Longitude | None = None


class AddressRead(AddressWrite):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    lat: Latitude = Field(...)
    lng: Longitude = Field(...)
