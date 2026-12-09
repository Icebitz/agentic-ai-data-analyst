from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from fastapi.responses import Response, StreamingResponse

from app.agents.llm import claude_available
from app.api.deps import current_principal, require, require_admin
from app.core import store
from app.core.config import get_settings
from app.core.errors import NotFound, PermissionDenied
from app.core.logging import request_id_var
from app.models.api import (
    ChatRequest,
    ChatResponse,
    CompareRequest,
    EvaluationRunRequest,
    ExportDecision,
    ExportRequest,
    LoginRequest,
    LoginResponse,
    SandboxRequest,
    SettingsUpdate,
    SqlRequest,
)
from app.providers.base import get_providers
from app.security import auth, policies
from app.security.policies import Principal
from app.services import analysis, datasets, exports, spark
from app.workflows.runner import run_analysis

router = APIRouter(prefix="/api")


# ------------------------------------------------------------------ auth
@router.post("/auth/login", response_model=LoginResponse, tags=["auth"])
def login(body: LoginRequest) -> LoginResponse:
    principal, token = auth.login(body.username, body.password)
    store.audit(action="auth.login", decision="allow", user_id=principal.user_id, role=principal.role)
    return LoginResponse(token=token, user_id=principal.user_id, role=principal.role)


@router.get("/auth/users", tags=["auth"])
def demo_users() -> list[dict]:
    return auth.demo_users()


@router.get("/auth/me", tags=["auth"])
def me(p: Principal = Depends(current_principal)) -> dict:
    return {"user_id": p.user_id, "role": p.role, "permissions": policies.describe(p.role)}


# ------------------------------------------------------------------ chat
@router.post("/chat", response_model=ChatResponse, tags=["chat"])
async def chat(body: ChatRequest, p: Principal = Depends(current_principal)) -> dict:
    return await run_analysis(body.question, p)


@router.post("/chat/stream", tags=["chat"])
async def chat_stream(body: ChatRequest, p: Principal = Depends(current_principal)) -> StreamingResponse:
    """Server-sent events: live execution events, then a final `result` event."""
    queue: asyncio.Queue[dict | None] = asyncio.Queue()
    request_id = request_id_var.get()

    async def produce() -> None:
        request_id_var.set(request_id)
        try:
            result = await run_analysis(body.question, p, sink=queue.put)
            await queue.put({"type": "result", "result": result})
        finally:
            await queue.put(None)

    async def stream():
        task = asyncio.create_task(produce())
        try:
            while (event := await queue.get()) is not None:
                yield f"event: {event['type']}\ndata: {json.dumps(event, default=str)}\n\n"
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ------------------------------------------------------------------ runs
@router.get("/runs", tags=["runs"])
def list_runs(limit: int = Query(50, ge=1, le=200), p: Principal = Depends(current_principal)) -> list[dict]:
    return store.list_runs(limit, user_id=None if p.role == "admin" else p.user_id)


@router.get("/runs/{run_id}", tags=["runs"])
def get_run(run_id: str, p: Principal = Depends(current_principal)) -> dict:
    run = store.get_run(run_id)
    if not run:
        raise NotFound("Run not found")
    if p.role != "admin" and run["user_id"] != p.user_id:
        raise PermissionDenied("You can only view your own runs")
    return run


@router.get("/metrics/summary", tags=["runs"])
def metrics_summary(p: Principal = Depends(current_principal)) -> dict:
    runs = [
        store.get_run(r["id"]) for r in store.list_runs(200, user_id=None if p.role == "admin" else p.user_id)
    ]
    runs = [r for r in runs if r]
    if not runs:
        return {"runs": 0}
    n = len(runs)
    evals = [r["evaluation"] for r in runs if r.get("evaluation")]
    tool_calls = [c for r in runs for c in r.get("tool_calls", [])]
    by_status: dict[str, int] = {}
    for r in runs:
        by_status[r["status"]] = by_status.get(r["status"], 0) + 1
    by_tool: dict[str, dict[str, Any]] = {}
    for c in tool_calls:
        t = by_tool.setdefault(c["tool"], {"calls": 0, "ok": 0, "denied": 0, "error": 0, "total_ms": 0})
        t["calls"] += 1
        t[c["status"] if c["status"] in ("ok", "denied", "error") else "error"] += 1
        t["total_ms"] += c.get("duration_ms") or 0
    for t in by_tool.values():
        t["avg_ms"] = round(t.pop("total_ms") / t["calls"])
    lat = sorted(r["duration_ms"] for r in runs)
    return {
        "runs": n,
        "by_status": by_status,
        "avg_latency_ms": round(sum(lat) / n),
        "p95_latency_ms": lat[min(n - 1, int(0.95 * n))],
        "total_tokens": sum((r.get("usage") or {}).get("total_tokens", 0) for r in runs),
        "total_cost_usd": round(sum((r.get("usage") or {}).get("cost_usd", 0.0) for r in runs), 4),
        "eval_pass_rate": round(sum(1 for e in evals if e["passed"]) / len(evals), 3) if evals else None,
        "tools": by_tool,
    }


# ------------------------------------------------------------------ datasets
@router.get("/datasets", tags=["datasets"])
def list_datasets(p: Principal = Depends(current_principal)) -> list[dict]:
    return datasets.list_datasets(p)


@router.get("/datasets/{name}/schema", tags=["datasets"])
def dataset_schema(name: str, p: Principal = Depends(current_principal)) -> dict:
    return datasets.get_schema(p, name)


@router.get("/datasets/{name}/preview", tags=["datasets"])
def dataset_preview(
    name: str, limit: int = Query(25, ge=1, le=100), p: Principal = Depends(current_principal)
):
    return datasets.preview(p, name, limit)


@router.get("/datasets/{name}/quality", tags=["datasets"])
def dataset_quality(name: str, p: Principal = Depends(current_principal)) -> dict:
    return analysis.data_quality_report(p, name)


@router.post("/datasets/compare", tags=["datasets"])
def compare(body: CompareRequest, p: Principal = Depends(current_principal)) -> dict:
    if body.engine == "spark":
        return spark.run_spark_job(p, "compare_datasets", {"base": body.base, "candidate": body.candidate})
    return analysis.compare_datasets(p, body.base, body.candidate)


@router.post("/sql", tags=["datasets"])
def run_sql(body: SqlRequest, p: Principal = Depends(current_principal)) -> dict:
    return datasets.execute_sql(p, body.sql, max_rows=body.max_rows)


# ------------------------------------------------------------------ evaluations
_eval_state: dict[str, Any] = {"running": False, "suite": None, "error": None}


def _run_eval(suite: str, p: Principal) -> None:
    from app.evaluations.runner import run_suite

    _eval_state.update(running=True, suite=suite, error=None)
    try:
        asyncio.run(run_suite(suite))
        store.audit(action="evaluation.run", decision="allow", user_id=p.user_id, role=p.role, resource=suite)
    except Exception as e:  # noqa: BLE001
        _eval_state["error"] = f"{type(e).__name__}: {e}"
    finally:
        _eval_state["running"] = False


@router.post("/evaluations/run", status_code=202, tags=["evaluations"])
def run_evaluations(
    body: EvaluationRunRequest,
    background: BackgroundTasks,
    p: Principal = Depends(require("can_run_evaluations")),
) -> dict:
    if _eval_state["running"]:
        return {"status": "already_running", "suite": _eval_state["suite"]}
    background.add_task(_run_eval, body.suite, p)
    return {"status": "started", "suite": body.suite}


@router.get("/evaluations/results", tags=["evaluations"])
def evaluation_results(p: Principal = Depends(current_principal)) -> dict:
    from app.evaluations.report import load_reports

    return {"status": {k: v for k, v in _eval_state.items()}, **load_reports()}


# ------------------------------------------------------------------ security & audit
@router.get("/audit/logs", tags=["security"])
def audit_logs(
    limit: int = Query(200, ge=1, le=1000),
    decision: str | None = None,
    p: Principal = Depends(current_principal),
) -> list[dict]:
    events = store.list_audit(limit, decision=decision)
    if not policies.policy(p.role).can_view_audit:
        events = [e for e in events if e["user_id"] == p.user_id]
    return events


@router.get("/security/permissions", tags=["security"])
def permissions(p: Principal = Depends(current_principal)) -> dict:
    return {"current": policies.describe(p.role), "roles": [policies.describe(r) for r in policies.POLICIES]}


@router.get("/exports", tags=["exports"])
def list_exports(p: Principal = Depends(current_principal)) -> list[dict]:
    return exports.list_exports(p)


@router.post("/exports/request", tags=["exports"])
def request_export(body: ExportRequest, p: Principal = Depends(current_principal)) -> dict:
    return exports.request_export(p, body.sql, body.reason)


@router.post("/exports/{export_id}/approve", tags=["exports"])
def approve_export(
    export_id: str, body: ExportDecision | None = None, p: Principal = Depends(current_principal)
) -> dict:
    return exports.decide_export(p, export_id, True, body.note if body else None)


@router.post("/exports/{export_id}/reject", tags=["exports"])
def reject_export(
    export_id: str, body: ExportDecision | None = None, p: Principal = Depends(current_principal)
) -> dict:
    return exports.decide_export(p, export_id, False, body.note if body else None)


@router.get("/exports/{export_id}/download", tags=["exports"])
def download_export(export_id: str, p: Principal = Depends(current_principal)) -> Response:
    location = exports.export_file(p, export_id)
    return Response(
        get_providers().storage.read_bytes(location),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{export_id}.csv"'},
    )


# ------------------------------------------------------------------ settings & sandbox
def _settings_view() -> dict:
    s = get_settings()
    from app.providers.local.spark_runner import LocalSparkRunner

    return {
        "execution_mode": s.execution_mode,
        "llm_mode": "claude" if claude_available() else "mock",
        "llm_mode_configured": s.llm_mode,
        "anthropic_key_configured": s.anthropic_api_key is not None,
        "claude_model": s.claude_model,
        "judge_model": s.judge_model,
        "llm_judge_enabled": s.llm_judge_enabled,
        "max_agent_turns": s.max_agent_turns,
        "max_corrections": s.max_corrections,
        "max_run_seconds": s.max_run_seconds,
        "max_budget_usd": s.max_budget_usd,
        "tool_timeout_seconds": s.tool_timeout_seconds,
        "max_result_rows": s.max_result_rows,
        "reference_date": str(s.reference_date),
        "pricing_per_mtok": {"input": s.price_input_per_mtok, "output": s.price_output_per_mtok},
        "spark_available": LocalSparkRunner.available() if s.execution_mode == "local" else True,
        "sandbox_enabled": s.sandbox_enabled,
        "aws": {
            "region": s.aws_region,
            "bucket": s.aws_s3_bucket,
            "glue_database": s.aws_glue_database,
            "athena_workgroup": s.aws_athena_workgroup,
        }
        if s.execution_mode == "aws"
        else None,
    }


@router.get("/settings", tags=["settings"])
def get_app_settings(p: Principal = Depends(current_principal)) -> dict:
    return _settings_view()


@router.put("/settings", tags=["settings"])
def update_settings(body: SettingsUpdate, p: Principal = Depends(require_admin)) -> dict:
    s = get_settings()
    changes = body.model_dump(exclude_none=True)
    for k, v in changes.items():
        setattr(s, k, v)
    store.audit(action="settings.update", decision="allow", user_id=p.user_id, role=p.role, details=changes)
    return _settings_view()


@router.post("/sandbox/run", tags=["sandbox"])
def sandbox_run(body: SandboxRequest, p: Principal = Depends(require("can_export"))) -> dict:
    from app.sandbox.runner import run_python

    if not get_settings().sandbox_enabled:
        raise PermissionDenied("Sandbox execution is disabled (SANDBOX_ENABLED=false)")
    result = run_python(body.code)
    store.audit(
        action="sandbox.run",
        decision="allow" if result["status"] != "rejected" else "deny",
        user_id=p.user_id,
        role=p.role,
        details={k: result[k] for k in ("status", "duration_ms")},
    )
    return result


@router.get("/providers", tags=["settings"])
def provider_info(p: Principal = Depends(current_principal)) -> dict:
    pr = get_providers()
    return {"mode": pr.mode, "query_engine": pr.query.name}
