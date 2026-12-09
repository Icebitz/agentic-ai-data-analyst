"""Dataset comparison, schema drift detection and data quality reports.

Implemented as server-generated SQL run in the caller's role scope, so the same logic works on
DuckDB (local) and Athena (AWS, transpiled by sqlglot). Equivalent PySpark jobs exist in
`spark_jobs/` for large datasets; `tests/test_spark_jobs.py` checks both paths agree.
"""

from __future__ import annotations

import difflib
from typing import Any

from app.core import store
from app.models.datasets import DATASETS
from app.security.policies import Principal
from app.services.datasets import get_schema, internal_query

NUMERIC = ("BIGINT", "INTEGER", "DOUBLE", "FLOAT", "DECIMAL", "HUGEINT", "SMALLINT", "REAL", "INT")
TOLERANCE = 0.005


def _q(name: str) -> str:
    return '"' + name.replace('"', "") + '"'


def _scalar(principal: Principal, sql: str) -> Any:
    return internal_query(principal, sql).rows[0][0]


def _is_numeric(t: str) -> bool:
    return t.upper().startswith(NUMERIC)


def detect_schema_drift(principal: Principal, base: str, candidate: str) -> dict[str, Any]:
    a = {c["name"]: c["type"] for c in get_schema(principal, base)["columns"]}
    b = {c["name"]: c["type"] for c in get_schema(principal, candidate)["columns"]}
    removed = sorted(set(a) - set(b))
    added = sorted(set(b) - set(a))
    renamed = {}
    for r in removed:
        best = max(added, key=lambda x: difflib.SequenceMatcher(None, r, x).ratio(), default=None)
        if best and a[r] == b[best] and difflib.SequenceMatcher(None, r, best).ratio() >= 0.6:
            renamed[r] = best
    type_changes = {c: {"from": a[c], "to": b[c]} for c in sorted(set(a) & set(b)) if a[c] != b[c]}
    result = {
        "base": base,
        "candidate": candidate,
        "has_drift": bool(removed or added or type_changes),
        "removed_columns": removed,
        "added_columns": added,
        "probable_renames": renamed,
        "type_changes": type_changes,
        "unchanged_columns": len(set(a) & set(b)) - len(type_changes),
    }
    store.audit(
        action="schema.drift",
        decision="allow",
        user_id=principal.user_id,
        role=principal.role,
        resource=f"{base},{candidate}",
        details={"has_drift": result["has_drift"]},
    )
    return result


def compare_datasets(
    principal: Principal, base: str, candidate: str, key: str | None = None, sample_size: int = 10
) -> dict[str, Any]:
    sa, sb = get_schema(principal, base), get_schema(principal, candidate)
    key = key or DATASETS[base].primary_key
    a_types = {c["name"]: c["type"] for c in sa["columns"]}
    b_types = {c["name"]: c["type"] for c in sb["columns"]}
    if key not in a_types or key not in b_types:
        raise ValueError(f"key column '{key}' must exist in both datasets")
    A, B, K = _q(base), _q(candidate), _q(key)
    skip = {key, "year", "month"}
    common = [c for c in a_types if c in b_types and c not in skip]

    rows_a = _scalar(principal, f"SELECT COUNT(*) FROM {A}")
    rows_b = _scalar(principal, f"SELECT COUNT(*) FROM {B}")
    dup = internal_query(
        principal,
        f"SELECT COUNT(*), COALESCE(SUM(n - 1), 0) FROM "
        f"(SELECT {K}, COUNT(*) AS n FROM {B} GROUP BY {K} HAVING COUNT(*) > 1) d",
    ).rows[0]
    missing = _scalar(
        principal, f"SELECT COUNT(*) FROM {A} a WHERE NOT EXISTS (SELECT 1 FROM {B} b WHERE b.{K} = a.{K})"
    )
    extra = _scalar(
        principal,
        f"SELECT COUNT(DISTINCT {K}) FROM {B} b WHERE NOT EXISTS (SELECT 1 FROM {A} a WHERE a.{K} = b.{K})",
    )

    exprs = []
    for c in common:
        ca, cb = f"a.{_q(c)}", f"b.{_q(c)}"
        if a_types[c] != b_types[c]:
            cb = f"TRY_CAST({cb} AS {a_types[c]})"
        if _is_numeric(a_types[c]):
            diff = f"ABS(CAST({ca} AS DOUBLE) - CAST({cb} AS DOUBLE)) > {TOLERANCE}"
        else:
            diff = f"CAST({ca} AS VARCHAR) <> CAST({cb} AS VARCHAR)"
        exprs.append(f"SUM(CASE WHEN {diff} THEN 1 ELSE 0 END)")
        exprs.append(f"SUM(CASE WHEN {ca} IS NOT NULL AND {cb} IS NULL THEN 1 ELSE 0 END)")
    changes: dict[str, dict[str, int]] = {}
    if exprs:
        b_dedup = (
            f"(SELECT * FROM (SELECT *, ROW_NUMBER() OVER (PARTITION BY {K} ORDER BY {K}) AS rn__ "
            f"FROM {B}) x WHERE rn__ = 1)"
        )
        row = internal_query(
            principal, f"SELECT {', '.join(exprs)} FROM {A} a JOIN {b_dedup} b ON a.{K} = b.{K}"
        ).rows[0]
        for i, c in enumerate(common):
            changed, nulls = int(row[2 * i] or 0), int(row[2 * i + 1] or 0)
            if changed or nulls:
                changes[c] = {"changed": changed, "nulls_introduced": nulls}

    missing_keys = [
        r[0]
        for r in internal_query(
            principal,
            f"SELECT a.{K} FROM {A} a WHERE NOT EXISTS (SELECT 1 FROM "
            f"{B} b WHERE b.{K} = a.{K}) ORDER BY 1 LIMIT {sample_size}",
        ).rows
    ]
    dup_keys = [
        r[0]
        for r in internal_query(
            principal, f"SELECT {K} FROM {B} GROUP BY {K} HAVING COUNT(*) > 1 ORDER BY 1 LIMIT {sample_size}"
        ).rows
    ]
    drift = detect_schema_drift(principal, base, candidate)
    result = {
        "base": base,
        "candidate": candidate,
        "key": key,
        "row_counts": {"base": rows_a, "candidate": rows_b, "difference": rows_b - rows_a},
        "missing_in_candidate": missing,
        "extra_in_candidate": extra,
        "duplicate_keys_in_candidate": int(dup[0]),
        "duplicate_extra_rows_in_candidate": int(dup[1]),
        "column_changes": changes,
        "schema_drift": {
            k: drift[k] for k in ("removed_columns", "added_columns", "probable_renames", "type_changes")
        },
        "samples": {"missing_keys": missing_keys, "duplicate_keys": dup_keys},
        "compared_columns": common,
        "engine": "sql",
    }
    store.audit(
        action="dataset.compare",
        decision="allow",
        user_id=principal.user_id,
        role=principal.role,
        resource=f"{base},{candidate}",
        details={"missing": missing, "duplicates": int(dup[0])},
    )
    return result


def data_quality_report(principal: Principal, dataset: str) -> dict[str, Any]:
    schema = get_schema(principal, dataset)
    T = _q(dataset)
    key = schema["primary_key"]
    cols = [c for c in schema["columns"] if not c.get("partition_key")]
    agg = ", ".join(
        f"SUM(CASE WHEN {_q(c['name'])} IS NULL THEN 1 ELSE 0 END), COUNT(DISTINCT {_q(c['name'])})"
        for c in cols
    )
    row = internal_query(principal, f"SELECT COUNT(*), COUNT(DISTINCT {_q(key)}), {agg} FROM {T}").rows[0]
    total, distinct_keys = int(row[0]), int(row[1])
    columns = []
    for i, c in enumerate(cols):
        nulls, distinct = int(row[2 + 2 * i] or 0), int(row[3 + 2 * i] or 0)
        columns.append(
            {
                "name": c["name"],
                "type": c["type"],
                "nulls": nulls,
                "null_pct": round(100 * nulls / total, 2) if total else 0.0,
                "distinct": distinct,
                "access": c["access"],
            }
        )
    exact_dupes = total - _scalar(principal, f"SELECT COUNT(*) FROM (SELECT DISTINCT * FROM {T}) d")
    checks: dict[str, Any] = {}
    names = {c["name"]: c["type"] for c in cols}
    if "amount" in names and _is_numeric(names["amount"]):
        checks["negative_amounts"] = _scalar(principal, f"SELECT COUNT(*) FROM {T} WHERE amount < 0")
    if "transaction_ts" in names and not names["transaction_ts"].upper().startswith("TIMESTAMP"):
        checks["transaction_ts_stored_as"] = names["transaction_ts"]
    if "quantity" in names and not _is_numeric(names["quantity"]):
        checks["non_numeric_quantity"] = _scalar(
            principal,
            f"SELECT COUNT(*) FROM {T} WHERE quantity IS NOT NULL AND TRY_CAST(quantity AS BIGINT) IS NULL",
        )
    issues = []
    if total - distinct_keys:
        issues.append(f"{total - distinct_keys} rows share a duplicated primary key ({key})")
    for c in columns:
        if c["nulls"] and c["name"] in ("customer_id", "amount", key):
            issues.append(f"{c['nulls']} null values in required column {c['name']}")
    score = max(
        0.0,
        100.0
        - 100.0
        * (
            (total - distinct_keys)
            + sum(c["nulls"] for c in columns if c["name"] in ("customer_id", "amount"))
        )
        / max(total, 1),
    )
    result = {
        "dataset": dataset,
        "row_count": total,
        "distinct_keys": distinct_keys,
        "duplicate_key_rows": total - distinct_keys,
        "exact_duplicate_rows": exact_dupes,
        "columns": columns,
        "validity_checks": checks,
        "issues": issues,
        "quality_score": round(score, 2),
    }
    store.audit(
        action="dataset.quality",
        decision="allow",
        user_id=principal.user_id,
        role=principal.role,
        resource=dataset,
        details={"issues": len(issues)},
    )
    return result
