from __future__ import annotations

from pydantic import BaseModel, Field


class InvokeRequest(BaseModel):
    message: str = Field(..., min_length=1, description="User message to the agent")
    conversation_id: str = Field(default="default", description="Thread ID for multi-turn conversations")


class InvokeResponse(BaseModel):
    conversation_id: str
    response: str
    intent: str | None = None
    active_skill: str | None = None


class SkillSummary(BaseModel):
    name: str
    description: str
    version: str
    tools: list[str]
    has_code: bool


class CreateSkillRequest(BaseModel):
    description: str = Field(..., min_length=10, description="Natural language description of what the skill should do")


class CreateSkillResponse(BaseModel):
    skill: SkillSummary
    file_path: str


class AddSkillRequest(BaseModel):
    content: str = Field(..., min_length=20, description="YAML or Markdown skill definition content")
    format: str = Field(default="yaml", description="'yaml' or 'markdown'")


class AddSkillResponse(BaseModel):
    skill: SkillSummary
    file_path: str


class InvokeSkillRequest(BaseModel):
    message: str = Field(..., min_length=1)
    conversation_id: str = "default"


class InvokeSkillResponse(BaseModel):
    conversation_id: str
    response: str
    skill_name: str


class ErrorResponse(BaseModel):
    detail: str
    error_type: str


class HealthResponse(BaseModel):
    status: str
    skills_loaded: int
    tools_available: int
