"""Dataset discovery, schema inspection and governed SQL execution."""

from __future__ import annotations

from typing import Any

from app.core import store
from app.core.config import get_settings
from app.core.errors import PermissionDenied
from app.providers.base import QueryResult, get_providers
from app.security import policies
from app.security.policies import Principal
from app.security.sql_validator import validate_sql


def _visible_columns(principal: Principal, table: dict[str, Any]) -> list[dict[str, Any]]:
    cols = []
    for c in table["columns"]:
        rule = policies.column_rule(principal.role, table["name"], c["name"])
        if rule != "deny":
            cols.append({**c, "access": rule})
    return cols


def require_table(principal: Principal, name: str) -> dict[str, Any]:
    table = get_providers().catalog.get_table(name)
    if not policies.can_read_table(principal.role, name):
        store.audit(
            action="dataset.read",
            decision="deny",
            user_id=principal.user_id,
            role=principal.role,
            resource=name,
            reason="table not permitted for role",
        )
        raise PermissionDenied(
            f"Role '{principal.role}' may not access dataset '{name}'",
            details={"table": name, "role": principal.role},
        )
    return table


def list_datasets(principal: Principal) -> list[dict[str, Any]]:
    out = []
    for t in get_providers().catalog.list_tables():
        if policies.can_read_table(principal.role, t["name"]):
            out.append(
                {
                    k: t[k]
                    for k in (
                        "name",
                        "description",
                        "domain",
                        "row_count",
                        "primary_key",
                        "partition_keys",
                        "format",
                    )
                }
                | {"column_count": len(t["columns"])}
            )
    return out


def get_schema(principal: Principal, name: str) -> dict[str, Any]:
    table = require_table(principal, name)
    hidden = len(table["columns"]) - len(_visible_columns(principal, table))
    return {k: v for k, v in table.items() if k != "columns"} | {
        "columns": _visible_columns(principal, table),
        "hidden_columns": hidden,
    }


def execute_sql(
    principal: Principal, sql: str, *, max_rows: int | None = None, timeout: float | None = None
) -> dict[str, Any]:
    s = get_settings()
    max_rows = min(max_rows or s.max_result_rows, s.max_result_rows)
    try:
        vq = validate_sql(sql, principal, max_rows=max_rows)
    except Exception as e:
        store.audit(
            action="sql.validate",
            decision="deny",
            user_id=principal.user_id,
            role=principal.role,
            resource="sql",
            reason=str(e),
            details={"sql": sql[:2000]},
        )
        raise
    result: QueryResult = get_providers().query.execute(
        vq.sql, principal, timeout=timeout or s.tool_timeout_seconds, max_rows=max_rows
    )
    store.audit(
        action="sql.execute",
        decision="allow",
        user_id=principal.user_id,
        role=principal.role,
        resource=",".join(vq.tables),
        reason="validated read-only query",
        details={
            "sql": vq.sql,
            "rows": result.row_count,
            "masked_columns": vq.masked_columns,
            "elapsed_ms": result.elapsed_ms,
        },
    )
    return {
        "sql": vq.sql,
        "tables": vq.tables,
        "masked_columns": vq.masked_columns,
        "columns": result.columns,
        "rows": result.rows,
        "row_count": result.row_count,
        "truncated": result.truncated,
        "elapsed_ms": result.elapsed_ms,
        "engine": result.engine,
        "bytes_scanned": result.bytes_scanned,
    }


def preview(principal: Principal, name: str, limit: int = 20) -> dict[str, Any]:
    require_table(principal, name)
    return execute_sql(principal, f'SELECT * FROM "{name}" LIMIT {int(min(limit, 100))}')


def internal_query(principal: Principal, sql: str, *, max_rows: int = 1000) -> QueryResult:
    """Run trusted, server-generated SQL (identifiers come from the catalog) in the role's scope."""
    s = get_settings()
    return get_providers().query.execute(sql, principal, timeout=s.tool_timeout_seconds, max_rows=max_rows)
