"""Runs one analysis end to end with run-level budgets (timeout, graph step limit), tracing and
persistence."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime
from typing import Any

from langgraph.errors import GraphRecursionError

from app.agents.data_agent import DataAgent
from app.agents.llm import claude_available
from app.core import store
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import log, new_id, run_id_var
from app.security.policies import Principal
from app.workflows import events
from app.workflows.analyst_graph import build_graph

logger = logging.getLogger("runner")
GRAPH_STEP_LIMIT = 16


def _leaf(exc: BaseException) -> BaseException:
    """Unwrap anyio/asyncio exception groups raised from the MCP stdio task group."""
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return exc


def _result_table(tool_calls: list[dict[str, Any]]) -> dict[str, Any] | None:
    for c in reversed(tool_calls):
        d = c.get("data") or {}
        if c.get("ok") and "columns" in d and "rows" in d:
            return {
                "columns": d["columns"],
                "rows": d["rows"][:200],
                "row_count": d["row_count"],
                "truncated": d.get("truncated", False),
                "masked_columns": d.get("masked_columns", []),
            }
    return None


async def run_analysis(
    question: str,
    principal: Principal,
    *,
    sink: events.EventSink | None = None,
    agent: DataAgent | None = None,
    use_evaluator: bool = True,
    persist: bool = True,
    variant: str = "default",
) -> dict[str, Any]:
    s = get_settings()
    run_id = new_id("run")
    run_id_var.set(run_id)
    trace = events.start(sink)
    started = time.perf_counter()
    await events.emit(
        "run_started",
        run_id=run_id,
        question=question,
        role=principal.role,
        llm_mode="claude" if claude_available() else "mock",
        model=s.claude_model,
    )
    graph = build_graph(agent, use_evaluator=use_evaluator)
    state: dict[str, Any] = {}
    status, error = "failed", None
    try:
        state = await asyncio.wait_for(
            graph.ainvoke(
                {"question": question, "principal": principal}, config={"recursion_limit": GRAPH_STEP_LIMIT}
            ),
            timeout=s.max_run_seconds,
        )
        status = state.get("status", "failed")
    except TimeoutError:
        status, error = "timeout", {"code": "timeout", "message": f"Run exceeded {s.max_run_seconds:.0f}s"}
    except GraphRecursionError:
        status, error = (
            "step_limit",
            {"code": "step_limit", "message": f"Exceeded {GRAPH_STEP_LIMIT} graph steps"},
        )
    except Exception as exc:  # noqa: BLE001
        e = _leaf(exc)
        if isinstance(e, AppError):
            status, error = ("budget_exceeded" if e.code == "budget_exceeded" else "failed"), e.to_dict()
        else:
            log(logger, logging.ERROR, "run failed", error=repr(e))
            error = {"code": "internal_error", "message": f"{type(e).__name__}: {str(e)[:200]}"}

    duration_ms = int((time.perf_counter() - started) * 1000)
    tool_calls = state.get("tool_calls", [])
    plan = state.get("plan")
    result = {
        "run_id": run_id,
        "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
        "variant": variant,
        "user_id": principal.user_id,
        "role": principal.role,
        "question": question,
        "status": status,
        "answer": state.get("answer") or (error or {}).get("message", "The run did not complete."),
        "error": error,
        "plan": plan.model_dump() if plan else None,
        "screen": state.get("screen"),
        "tool_calls": tool_calls,
        "sql": [
            c["input"]["sql"]
            for c in tool_calls
            if c["tool"] in ("execute_sql", "request_data_export") and "sql" in c.get("input", {})
        ],
        "table": _result_table(tool_calls),
        "evaluation": state.get("evaluation"),
        "attempts": state.get("attempts", 0),
        "usage": {
            **(state.get("usage") or {}),
            "llm_mode": "claude" if claude_available() else "mock",
            "model": s.claude_model if claude_available() else "mock",
        },
        "duration_ms": duration_ms,
        "events": trace,
    }
    await events.emit("run_finished", run_id=run_id, status=status, duration_ms=duration_ms)
    log(logger, logging.INFO, "run finished", status=status, duration_ms=duration_ms, tools=len(tool_calls))
    if persist:
        store.save_run(result)
    return result
