from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.schemas.profile import Allergen, Budget, DatasetCity, Diet


class EvalTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    diet: Diet
    allergens: list[Allergen]
    city: DatasetCity
    budget: Budget

    @field_validator("budget", mode="before")
    @classmethod
    def numeric_budget(cls, value):
        if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
            raise ValueError("Budget must be a number.")
        return value


class EvalTokenResponse(BaseModel):
    token: str = Field(repr=False)
