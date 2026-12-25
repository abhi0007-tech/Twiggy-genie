from typing import Literal

from pydantic import BaseModel

from backend.schemas.catalogue import SearchDishRead


class SuggestionsResponse(BaseModel):
    bucket: Literal["breakfast", "lunch", "snacks", "dinner", "late_night"]
    label: str
    dishes: list[SearchDishRead]
