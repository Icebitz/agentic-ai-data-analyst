"""Governed execution wrapper shared by all MCP tools: principal resolution, timeout,
error mapping, audit logging and context-size budgeting."""

from __future__ import annotations

import asyncio
import functools
import json
import os
import time
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, Field

from app.core import store
from app.core.config import get_settings
from app.core.errors import AppError, AuthenticationFailed, ToolTimeout
from app.core.logging import request_id_var, run_id_var
from app.security.policies import POLICIES, Principal


class ToolError(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ToolResult(BaseModel):
    """Uniform structured output for every tool."""

    ok: bool
    tool: str
    data: dict[str, Any] | None = None
    error: ToolError | None = None
    duration_ms: int = 0
    truncated_for_context: bool = False


def current_principal() -> Principal:
    """The MCP server process is spawned by the backend with the authenticated user's identity.
    The model cannot change these values; missing identity fails closed."""
    user, role = os.environ.get("AGENT_USER_ID"), os.environ.get("AGENT_ROLE")
    if not user or role not in POLICIES:
        raise AuthenticationFailed("MCP server started without a valid principal")
    return Principal(user_id=user, role=role)  # type: ignore[arg-type]


def init_correlation() -> None:
    request_id_var.set(os.environ.get("AGENT_REQUEST_ID", "-"))
    run_id_var.set(os.environ.get("AGENT_RUN_ID", "-"))


def _fit_context(data: dict[str, Any], max_chars: int) -> tuple[dict[str, Any], bool]:
    if len(json.dumps(data, default=str)) <= max_chars or not isinstance(data.get("rows"), list):
        return data, False
    rows = data["rows"]
    while rows and len(json.dumps({**data, "rows": rows}, default=str)) > max_chars:
        rows = rows[: max(1, len(rows) // 2)] if len(rows) > 1 else []
    return {**data, "rows": rows, "rows_returned_to_model": len(rows)}, True


def governed(name: str, timeout: Callable[[], float] | None = None):
    """Decorate a sync tool implementation `fn(principal, **args) -> dict`."""

    def decorator(fn: Callable[..., dict[str, Any]]):
        @functools.wraps(fn)
        async def wrapper(*args: Any, **kwargs: Any) -> ToolResult:
            started = time.perf_counter()
            principal = None
            limit = (timeout or (lambda: get_settings().tool_timeout_seconds))()
            try:
                principal = current_principal()
                data = await asyncio.wait_for(
                    asyncio.to_thread(fn, principal, *args, **kwargs), timeout=limit
                )
                data, trimmed = _fit_context(data, get_settings().max_context_chars)
                result = ToolResult(ok=True, tool=name, data=data, truncated_for_context=trimmed)
                decision = "allow"
            except TimeoutError:
                err = ToolTimeout(f"Tool '{name}' exceeded {limit:.0f}s timeout")
                result = ToolResult(ok=False, tool=name, error=ToolError(**err.to_dict()))
                decision = "error"
            except AppError as e:
                result = ToolResult(ok=False, tool=name, error=ToolError(**e.to_dict()))
                decision = (
                    "deny"
                    if e.code in ("permission_denied", "query_rejected", "authentication_failed")
                    else "error"
                )
            except (ValueError, KeyError) as e:
                result = ToolResult(
                    ok=False, tool=name, error=ToolError(code="validation_error", message=str(e))
                )
                decision = "error"
            except Exception as e:  # noqa: BLE001 - tools must never crash the server
                result = ToolResult(
                    ok=False, tool=name, error=ToolError(code="internal_error", message=type(e).__name__)
                )
                decision = "error"
            result.duration_ms = int((time.perf_counter() - started) * 1000)
            store.audit(
                action=f"tool.{name}",
                decision=decision,
                user_id=principal.user_id if principal else None,
                role=principal.role if principal else None,
                resource=name,
                reason=result.error.message if result.error else None,
                details={
                    "args": {k: (str(v)[:500]) for k, v in kwargs.items()},
                    "duration_ms": result.duration_ms,
                },
            )
            return result

        return wrapper

    return decorator
