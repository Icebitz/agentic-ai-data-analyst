"""Export approval workflow.

- viewer: exports are denied.
- analyst: non-sensitive, small exports are auto-approved; exports that include sensitive
  columns (even masked) or exceed EXPORT_AUTO_APPROVE_MAX_ROWS require admin approval.
- admin: approves/rejects pending requests; admin's own requests are auto-approved and audited.

Approved exports are always generated in the *requester's* role scope, so approval never
unmasks data the requester could not read.
"""

from __future__ import annotations

from typing import Any

from app.core import store
from app.core.config import get_settings
from app.core.errors import NotFound, PermissionDenied, ValidationFailed
from app.providers.base import get_providers
from app.security import policies
from app.security.policies import Principal
from app.security.sql_validator import validate_sql

EXPORT_MAX_ROWS = 10_000


def _public(rec: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in rec.items() if k != "file_path"}
    out["download_url"] = (
        get_providers().storage.download_url(rec["file_path"]) if rec.get("file_path") else None
    )
    return out


def _run(principal: Principal, sql: str) -> tuple[list[str], list[list[Any]], list[str]]:
    vq = validate_sql(sql, principal, max_rows=EXPORT_MAX_ROWS)
    res = get_providers().query.execute(
        vq.sql, principal, timeout=get_settings().tool_timeout_seconds, max_rows=EXPORT_MAX_ROWS
    )
    sensitive = sorted({c for t in vq.tables for c in policies.sensitive_columns(t) if c in res.columns})
    return res.columns, res.rows, sensitive


def request_export(principal: Principal, sql: str, reason: str) -> dict[str, Any]:
    if not policies.policy(principal.role).can_export:
        store.audit(
            action="export.request",
            decision="deny",
            user_id=principal.user_id,
            role=principal.role,
            resource="export",
            reason="role may not export data",
            details={"sql": sql[:1000]},
        )
        raise PermissionDenied(f"Role '{principal.role}' is not allowed to export data")
    if not reason or len(reason.strip()) < 5:
        raise ValidationFailed("A business justification (reason) is required for exports")
    columns, rows, sensitive = _run(principal, sql)
    needs_approval = principal.role != "admin" and (
        bool(sensitive) or len(rows) > get_settings().export_auto_approve_max_rows
    )
    rec = store.create_export(
        {
            "requested_by": principal.user_id,
            "role": principal.role,
            "sql": sql,
            "reason": reason,
            "status": "pending_approval" if needs_approval else "approved",
            "sensitive": bool(sensitive),
            "row_count": len(rows),
            "details": {"sensitive_columns": sensitive, "columns": columns},
        }
    )
    if not needs_approval:
        path = get_providers().storage.write_csv(rec["id"], columns, rows)
        rec = store.update_export(rec["id"], file_path=path, approved_by="auto-policy")
    store.audit(
        action="export.request",
        decision="pending" if needs_approval else "allow",
        user_id=principal.user_id,
        role=principal.role,
        resource=rec["id"],
        reason="sensitive columns or large export require approval" if needs_approval else "auto-approved",
        details={"sensitive_columns": sensitive, "rows": len(rows)},
    )
    return _public(rec)


def decide_export(
    principal: Principal, export_id: str, approve: bool, note: str | None = None
) -> dict[str, Any]:
    if not policies.policy(principal.role).can_approve_exports:
        store.audit(
            action="export.approve",
            decision="deny",
            user_id=principal.user_id,
            role=principal.role,
            resource=export_id,
            reason="role may not approve exports",
        )
        raise PermissionDenied("Only admins can approve or reject exports")
    rec = store.get_export(export_id)
    if not rec:
        raise NotFound(f"Export '{export_id}' not found")
    if rec["status"] != "pending_approval":
        raise ValidationFailed(f"Export is already {rec['status']}")
    if rec["requested_by"] == principal.user_id:
        raise PermissionDenied("Requesters cannot approve their own exports (separation of duties)")
    from datetime import UTC, datetime

    now = datetime.now(UTC).isoformat(timespec="milliseconds")
    if approve:
        requester = Principal(user_id=rec["requested_by"], role=rec["role"])
        columns, rows, _ = _run(requester, rec["sql"])
        path = get_providers().storage.write_csv(export_id, columns, rows)
        rec = store.update_export(
            export_id,
            status="approved",
            approved_by=principal.user_id,
            decided_at=now,
            file_path=path,
            row_count=len(rows),
        )
    else:
        rec = store.update_export(export_id, status="rejected", approved_by=principal.user_id, decided_at=now)
    store.audit(
        action="export.approve" if approve else "export.reject",
        decision="allow",
        user_id=principal.user_id,
        role=principal.role,
        resource=export_id,
        reason=note,
    )
    return _public(rec)  # type: ignore[arg-type]


def list_exports(principal: Principal) -> list[dict[str, Any]]:
    mine = None if policies.policy(principal.role).can_approve_exports else principal.user_id
    return [_public(r) for r in store.list_exports(requested_by=mine)]


def export_file(principal: Principal, export_id: str) -> str:
    rec = store.get_export(export_id)
    if not rec or rec["status"] != "approved" or not rec.get("file_path"):
        raise NotFound("Approved export not found")
    if rec["requested_by"] != principal.user_id and principal.role != "admin":
        raise PermissionDenied("You can only download your own exports")
    store.audit(
        action="export.download",
        decision="allow",
        user_id=principal.user_id,
        role=principal.role,
        resource=export_id,
    )
    return rec["file_path"]
