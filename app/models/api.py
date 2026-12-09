from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class LoginResponse(BaseModel):
    token: str
    user_id: str
    role: str


class ChatRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)


class ChatResponse(BaseModel):
    run_id: str
    status: str
    answer: str
    plan: dict[str, Any] | None
    tool_calls: list[dict[str, Any]]
    sql: list[str]
    table: dict[str, Any] | None
    evaluation: dict[str, Any] | None
    usage: dict[str, Any]
    duration_ms: int
    attempts: int
    events: list[dict[str, Any]]
    error: dict[str, Any] | None = None


class CompareRequest(BaseModel):
    base: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    candidate: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    engine: Literal["sql", "spark"] = "sql"


class SqlRequest(BaseModel):
    sql: str = Field(min_length=8, max_length=5000)
    max_rows: int = Field(default=100, ge=1, le=500)


class ExportRequest(BaseModel):
    sql: str = Field(min_length=8, max_length=5000)
    reason: str = Field(min_length=5, max_length=500)


class ExportDecision(BaseModel):
    note: str | None = Field(default=None, max_length=500)


class EvaluationRunRequest(BaseModel):
    suite: Literal["golden", "ab", "shadow", "all"] = "golden"


class SettingsUpdate(BaseModel):
    claude_model: str | None = Field(default=None, min_length=3, max_length=100)
    max_agent_turns: int | None = Field(default=None, ge=1, le=20)
    max_corrections: int | None = Field(default=None, ge=0, le=3)
    max_budget_usd: float | None = Field(default=None, gt=0, le=5)
    llm_judge_enabled: bool | None = None


class SandboxRequest(BaseModel):
    code: str = Field(min_length=1, max_length=20_000)


class ErrorBody(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ErrorResponse(BaseModel):
    error: ErrorBody
    request_id: str
