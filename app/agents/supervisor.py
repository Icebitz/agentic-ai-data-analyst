"""Supervisor: understands the request and produces a bounded execution plan. Orchestration
(state, loops, budgets) lives in the LangGraph workflow; the supervisor only reasons."""

from __future__ import annotations

from typing import Any

from app.agents.llm import claude_available, structured_call
from app.agents.mock_llm import mock_plan
from app.core.config import get_settings
from app.models.agent import Plan
from app.models.datasets import DATASETS

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": list(Plan.model_fields["intent"].annotation.__args__)},
        "tasks": {
            "type": "array",
            "items": {"type": "string"},
            "maxItems": 5,
            "description": "Ordered, concrete sub-tasks for the data agent",
        },
        "datasets": {"type": "array", "items": {"type": "string", "enum": list(DATASETS)}},
        "expected_tools": {"type": "array", "items": {"type": "string"}},
        "requires_data": {"type": "boolean"},
        "rationale": {"type": "string", "description": "One sentence, no hidden reasoning"},
    },
    "required": ["intent", "tasks", "datasets", "expected_tools", "requires_data"],
}

SYSTEM = """You are the supervisor of an enterprise data analysis system. Classify the user's request and
break it into at most 5 concrete sub-tasks for a data agent that has these MCP tools: list_datasets,
get_dataset_schema, execute_sql, run_spark_job, compare_datasets, detect_schema_drift, get_data_quality_report,
request_data_export. Datasets: {datasets}. Today's reference date is {ref}. Do not decide on permissions -
access control is enforced by the platform."""


async def plan(question: str, usage: dict[str, Any]) -> Plan:
    if not claude_available():
        return mock_plan(question)
    s = get_settings()
    out = await structured_call(
        model=s.claude_model,
        system=SYSTEM.format(
            datasets=", ".join(f"{k}: {v.description}" for k, v in DATASETS.items()), ref=s.reference_date
        ),
        user=question,
        tool_name="submit_plan",
        tool_description="Submit the execution plan",
        schema=PLAN_SCHEMA,
        usage=usage,
        max_tokens=600,
    )
    return Plan.model_validate(out)
