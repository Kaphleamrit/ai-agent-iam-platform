from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class ToolRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    resource_id: str = Field(pattern=r"^[a-z][a-z0-9-]{0,63}$")
    action: Literal["read", "export"]


class ExecutionRequest(ToolRequest):
    approval_id: str | None = Field(default=None, max_length=36)


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    approve: bool
