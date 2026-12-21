from typing import Generic, Literal, TypeVar

from mcp.types import CallToolResult, TextContent
from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.schemas.catalogue import MenuQuery


class MenuRequest(MenuQuery):
    restaurant_id: str = Field(min_length=1, max_length=32)


class ToolRejection(BaseModel):
    code: Literal["CITY_MISMATCH", "PROFILE_REQUIRED", "ADDRESS_REQUIRED", "ADDRESS_NOT_FOUND",
                  "RESTAURANT_NOT_FOUND", "AUTHENTICATION_REQUIRED", "INVALID_ARGUMENTS", "INTERNAL_ERROR"]
    message: str


T = TypeVar("T", bound=BaseModel)


class ToolResponse(BaseModel, Generic[T]):
    model_config = ConfigDict(extra="forbid")

    data: T | None = None
    error: ToolRejection | None = None

    @model_validator(mode="after")
    def exactly_one_outcome(self):
        if (self.data is None) == (self.error is None):
            raise ValueError("Exactly one of data or error is required.")
        return self

    def as_mcp(self) -> CallToolResult:
        return CallToolResult(isError=self.error is not None,
                              content=[TextContent(type="text", text=self.model_dump_json(exclude_none=True))],
                              structuredContent=self.model_dump(mode="json", exclude_none=True))
