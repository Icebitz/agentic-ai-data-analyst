"""Deterministic RBAC + tag-based column policies. This module is the authorization boundary;
LLM output never changes these decisions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.models.datasets import DATASETS

Role = Literal["admin", "analyst", "viewer"]
ColumnRule = Literal["allow", "mask", "deny"]


@dataclass(frozen=True)
class Principal:
    user_id: str
    role: Role


@dataclass(frozen=True)
class RolePolicy:
    description: str
    tables: frozenset[str]
    tag_rules: dict[str, ColumnRule]  # sensitivity tag -> rule
    can_export: bool
    can_approve_exports: bool
    can_run_spark: frozenset[str]
    can_view_audit: bool
    can_run_evaluations: bool


ALL_TABLES = frozenset(DATASETS)

POLICIES: dict[str, RolePolicy] = {
    "admin": RolePolicy(
        description="Full access to all datasets and unmasked sensitive columns; approves exports.",
        tables=ALL_TABLES,
        tag_rules={"pii": "allow", "payment": "allow"},
        can_export=True,
        can_approve_exports=True,
        can_run_spark=frozenset({"csv_to_parquet", "compare_datasets", "schema_validation", "data_quality"}),
        can_view_audit=True,
        can_run_evaluations=True,
    ),
    "analyst": RolePolicy(
        description="All datasets; PII and payment columns are masked. Sensitive exports need approval.",
        tables=ALL_TABLES,
        tag_rules={"pii": "mask", "payment": "mask"},
        can_export=True,
        can_approve_exports=False,
        can_run_spark=frozenset({"compare_datasets", "schema_validation", "data_quality"}),
        can_view_audit=False,
        can_run_evaluations=True,
    ),
    "viewer": RolePolicy(
        description="Aggregated sales data only. No customer table, no sensitive columns, no exports.",
        tables=frozenset({"products", "orders", "transactions", "transactions_v2"}),
        tag_rules={"pii": "deny", "payment": "deny"},
        can_export=False,
        can_approve_exports=False,
        can_run_spark=frozenset(),
        can_view_audit=False,
        can_run_evaluations=False,
    ),
}


def policy(role: str) -> RolePolicy:
    if role not in POLICIES:
        raise ValueError(f"unknown role {role!r}")
    return POLICIES[role]


def can_read_table(role: str, table: str) -> bool:
    return table in policy(role).tables


def column_rule(role: str, table: str, column: str) -> ColumnRule:
    ds = DATASETS.get(table)
    tag = ds.tags.get(column) if ds else None
    if tag is None:
        return "allow"
    return policy(role).tag_rules.get(tag, "deny")


def sensitive_columns(table: str) -> dict[str, str]:
    ds = DATASETS.get(table)
    return dict(ds.tags) if ds else {}


def describe(role: str) -> dict:
    p = policy(role)
    return {
        "role": role,
        "description": p.description,
        "tables": sorted(p.tables),
        "column_rules": {
            t: {c: column_rule(role, t, c) for c in DATASETS[t].tags}
            for t in sorted(p.tables)
            if DATASETS[t].tags
        },
        "can_export": p.can_export,
        "can_approve_exports": p.can_approve_exports,
        "spark_jobs": sorted(p.can_run_spark),
        "can_view_audit": p.can_view_audit,
        "can_run_evaluations": p.can_run_evaluations,
    }
