from __future__ import annotations

from pydantic import BaseModel, Field


class SkillDefinition(BaseModel):
    name: str = Field(..., pattern=r"^[a-z0-9_-]+$", min_length=1, max_length=64)
    description: str = Field(..., min_length=5)
    version: str = "1.0.0"
    tools: list[str] = Field(default_factory=list)
    instructions: str = Field(..., min_length=20)
    code: str | None = None
