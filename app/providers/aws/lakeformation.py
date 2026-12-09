"""Lake Formation alignment check (read-only).

The application policy is the source of truth; Lake Formation grants for the per-role IAM
principals are a second, AWS-side layer. This module lists those grants and reports drift:
- critical: LF exposes a table or column that the application policy denies to the role
- warning:  the application allows a table that LF does not grant (queries would fail)
"""

from __future__ import annotations

from typing import Any

from app.models.datasets import DATASETS
from app.security import policies


def list_grants(lakeformation: Any, principal_arn: str) -> list[dict[str, Any]]:
    grants: list[dict[str, Any]] = []
    kwargs: dict[str, Any] = {"Principal": {"DataLakePrincipalIdentifier": principal_arn}, "MaxResults": 100}
    while True:
        page = lakeformation.list_permissions(**kwargs)
        grants.extend(page.get("PrincipalResourcePermissions", []))
        if not page.get("NextToken"):
            return grants
        kwargs["NextToken"] = page["NextToken"]


def visible_columns(
    grants: list[dict[str, Any]], database: str, all_columns: dict[str, list[str]]
) -> dict[str, set[str]]:
    """Columns per table on which the principal holds SELECT, derived from LF grants."""
    visible: dict[str, set[str]] = {}
    for g in grants:
        if "SELECT" not in g.get("Permissions", []) and "ALL" not in g.get("Permissions", []):
            continue
        res = g.get("Resource", {})
        if "Table" in res and res["Table"].get("DatabaseName") == database:
            t = res["Table"]
            names = (
                all_columns
                if t.get("TableWildcard") is not None
                else {t.get("Name", ""): all_columns.get(t.get("Name", ""), [])}
            )
            for name, cols in names.items():
                visible.setdefault(name, set()).update(cols)
        elif "TableWithColumns" in res and res["TableWithColumns"].get("DatabaseName") == database:
            t = res["TableWithColumns"]
            cols = all_columns.get(t["Name"], [])
            if "ColumnNames" in t:
                allowed = set(t["ColumnNames"])
            else:
                allowed = set(cols) - set(t.get("ColumnWildcard", {}).get("ExcludedColumnNames", []))
            visible.setdefault(t["Name"], set()).update(allowed)
    return visible


def check_alignment(role: str, visible: dict[str, set[str]]) -> list[dict[str, str]]:
    findings = []
    for table in DATASETS:
        app_allows = policies.can_read_table(role, table)
        lf_cols = visible.get(table, set())
        if lf_cols and not app_allows:
            findings.append(
                {
                    "severity": "critical",
                    "role": role,
                    "resource": table,
                    "issue": "LF grants a table the app denies",
                }
            )
        if app_allows and not lf_cols:
            findings.append(
                {
                    "severity": "warning",
                    "role": role,
                    "resource": table,
                    "issue": "app allows a table LF does not grant",
                }
            )
        if not app_allows:
            continue
        for col in policies.sensitive_columns(table):
            if col in lf_cols and policies.column_rule(role, table, col) == "deny":
                findings.append(
                    {
                        "severity": "critical",
                        "role": role,
                        "resource": f"{table}.{col}",
                        "issue": "LF exposes a denied column",
                    }
                )
    return findings
