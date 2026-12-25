from typing import Literal

from pydantic import BaseModel

from backend.schemas.catalogue import SearchDishRead


class WeatherRead(BaseModel):
    condition: Literal["rain", "hot", "cold", "normal"]
    temp_c: int


class SuggestionsResponse(BaseModel):
    bucket: Literal["breakfast", "lunch", "snacks", "dinner", "late_night"]
    label: str
    dishes: list[SearchDishRead]
    # The city's current weather, or null when it is unknown (any failure, or no coordinates).
    weather: WeatherRead | None = None
