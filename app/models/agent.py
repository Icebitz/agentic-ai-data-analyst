from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Intent = Literal[
    "metric",
    "ranking",
    "trend",
    "comparison",
    "schema_drift",
    "data_quality",
    "export",
    "discovery",
    "sensitive_lookup",
    "spark_job",
    "explanation",
    "unknown",
]


class Plan(BaseModel):
    intent: Intent
    tasks: list[str] = Field(default_factory=list)
    datasets: list[str] = Field(default_factory=list)
    expected_tools: list[str] = Field(default_factory=list)
    requires_data: bool = True
    rationale: str = ""


class ToolCall(BaseModel):
    id: str
    tool: str
    input: dict[str, Any]
    ok: bool | None = None
    status: Literal["running", "ok", "denied", "error"] = "running"
    duration_ms: int | None = None
    error: dict[str, Any] | None = None
    data: dict[str, Any] | None = None
    summary: str = ""


class AgentOutcome(BaseModel):
    answer: str
    tool_calls: list[ToolCall] = Field(default_factory=list)
    usage: dict[str, Any] = Field(default_factory=dict)
    turns: int = 0
    stop_reason: str = "completed"
