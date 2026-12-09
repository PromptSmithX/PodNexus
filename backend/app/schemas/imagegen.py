from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class MuseStatus(BaseModel):
    muse4ai: Literal["starting", "running", "outdated", "failed", "not_installed"]
    connection: Literal["ready", "needs_login", "quota_limited", "error"]
    message: str | None = None


class GenerationError(BaseModel):
    code: str
    message: str


class GeneratedOutput(BaseModel):
    mime: str
    size: int


class GenerationItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    prompt: str
    mode: Literal["text", "reference"]
    repeat: int
    status: Literal[
        "queued", "submitting", "running", "succeeded", "failed", "ambiguous", "canceled"
    ]
    outputs: list[GeneratedOutput]
    error: GenerationError | None
    created_at: datetime
    finished_at: datetime | None


class RetryGeneration(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm_ambiguous: bool = Field(
        False, description="User checked Muse and accepts possible duplicate generation"
    )
