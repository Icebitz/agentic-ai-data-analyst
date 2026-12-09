"""Small SQLite persistence layer for audit events, agent runs and export requests.

SQLite (WAL mode) is shared by the API process and the MCP server subprocess. In production
this would be Postgres/DynamoDB plus a log pipeline; the interface stays the same.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.core.logging import new_id, request_id_var, run_id_var

SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_events (
    id TEXT PRIMARY KEY,
    ts TEXT NOT NULL,
    request_id TEXT,
    run_id TEXT,
    user_id TEXT,
    role TEXT,
    action TEXT NOT NULL,
    resource TEXT,
    decision TEXT NOT NULL,
    reason TEXT,
    details TEXT
);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_events(ts);
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    ts TEXT NOT NULL,
    user_id TEXT,
    role TEXT,
    question TEXT,
    status TEXT,
    duration_ms INTEGER,
    total_tokens INTEGER,
    cost_usd REAL,
    payload TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_ts ON runs(ts);
CREATE TABLE IF NOT EXISTS exports (
    id TEXT PRIMARY KEY,
    ts TEXT NOT NULL,
    requested_by TEXT,
    role TEXT,
    sql TEXT,
    reason TEXT,
    status TEXT,
    sensitive INTEGER,
    row_count INTEGER,
    approved_by TEXT,
    decided_at TEXT,
    file_path TEXT,
    details TEXT
);
"""

_lock = threading.Lock()
_initialized: set[str] = set()


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


@contextmanager
def connect(db_path: Path | None = None):
    path = Path(db_path or get_settings().db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        key = str(path)
        if key not in _initialized:
            with _lock:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.executescript(SCHEMA)
                _initialized.add(key)
        yield conn
        conn.commit()
    finally:
        conn.close()


def _row(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    for k in ("details", "payload"):
        if d.get(k):
            d[k] = json.loads(d[k])
    return d


# ---------------------------------------------------------------- audit
def audit(
    *,
    action: str,
    decision: str,
    user_id: str | None,
    role: str | None,
    resource: str | None = None,
    reason: str | None = None,
    details: dict | None = None,
) -> str:
    event_id = new_id("evt")
    with connect() as c:
        c.execute(
            "INSERT INTO audit_events VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                event_id,
                _now(),
                request_id_var.get(),
                run_id_var.get(),
                user_id,
                role,
                action,
                resource,
                decision,
                reason,
                json.dumps(details or {}, default=str),
            ),
        )
    return event_id


def list_audit(limit: int = 200, decision: str | None = None, run_id: str | None = None) -> list[dict]:
    q, args = "SELECT * FROM audit_events WHERE 1=1", []
    if decision:
        q += " AND decision = ?"
        args.append(decision)
    if run_id:
        q += " AND run_id = ?"
        args.append(run_id)
    q += " ORDER BY ts DESC LIMIT ?"
    args.append(limit)
    with connect() as c:
        return [_row(r) for r in c.execute(q, args).fetchall()]


# ---------------------------------------------------------------- runs
def save_run(run: dict) -> None:
    with connect() as c:
        c.execute(
            "INSERT OR REPLACE INTO runs VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                run["run_id"],
                run.get("ts") or _now(),
                run.get("user_id"),
                run.get("role"),
                run.get("question"),
                run.get("status"),
                run.get("duration_ms"),
                (run.get("usage") or {}).get("total_tokens"),
                (run.get("usage") or {}).get("cost_usd"),
                json.dumps(run, default=str),
            ),
        )


def list_runs(limit: int = 50, user_id: str | None = None) -> list[dict]:
    q, args = (
        "SELECT id, ts, user_id, role, question, status, duration_ms, total_tokens, cost_usd FROM runs",
        [],
    )
    if user_id:
        q += " WHERE user_id = ?"
        args.append(user_id)
    q += " ORDER BY ts DESC LIMIT ?"
    args.append(limit)
    with connect() as c:
        return [dict(r) for r in c.execute(q, args).fetchall()]


def get_run(run_id: str) -> dict | None:
    with connect() as c:
        r = c.execute("SELECT payload FROM runs WHERE id = ?", (run_id,)).fetchone()
    return json.loads(r["payload"]) if r else None


# ---------------------------------------------------------------- exports
def create_export(rec: dict) -> dict:
    rec = {"id": new_id("exp"), "ts": _now(), **rec}
    with connect() as c:
        c.execute(
            "INSERT INTO exports (id, ts, requested_by, role, sql, reason, status, sensitive, row_count, "
            "file_path, details) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                rec["id"],
                rec["ts"],
                rec["requested_by"],
                rec["role"],
                rec["sql"],
                rec.get("reason"),
                rec["status"],
                int(rec.get("sensitive", False)),
                rec.get("row_count"),
                rec.get("file_path"),
                json.dumps(rec.get("details") or {}),
            ),
        )
    return get_export(rec["id"])  # type: ignore[return-value]


def update_export(export_id: str, **fields: Any) -> dict | None:
    if "details" in fields:
        fields["details"] = json.dumps(fields["details"])
    sets = ", ".join(f"{k} = ?" for k in fields)
    with connect() as c:
        c.execute(f"UPDATE exports SET {sets} WHERE id = ?", [*fields.values(), export_id])
    return get_export(export_id)


def get_export(export_id: str) -> dict | None:
    with connect() as c:
        r = c.execute("SELECT * FROM exports WHERE id = ?", (export_id,)).fetchone()
    return _row(r) if r else None


def list_exports(limit: int = 100, requested_by: str | None = None) -> list[dict]:
    q, args = "SELECT * FROM exports", []
    if requested_by:
        q += " WHERE requested_by = ?"
        args.append(requested_by)
    q += " ORDER BY ts DESC LIMIT ?"
    args.append(limit)
    with connect() as c:
        return [_row(r) for r in c.execute(q, args).fetchall()]
