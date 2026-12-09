"""Parser-based SQL validation (sqlglot). Enforces: single read-only SELECT, approved tables,
approved functions, column-level policy and a row limit. Keyword filtering is not used."""

from __future__ import annotations

from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from app.core.errors import PermissionDenied, QueryRejected
from app.models.datasets import DATASETS
from app.security import policies

MAX_SQL_LENGTH = 5_000

ALLOWED_FUNCTIONS = frozenset(
    {
        # aggregates
        "SUM",
        "AVG",
        "COUNT",
        "MIN",
        "MAX",
        "MEDIAN",
        "STDDEV",
        "STDDEV_SAMP",
        "STDDEV_POP",
        "VARIANCE",
        "APPROX_DISTINCT",
        "PERCENTILE_CONT",
        "PERCENTILE_DISP",
        "COUNT_IF",
        "ANY_VALUE",
        "ARRAY_AGG",
        "GROUP_CONCAT",
        "QUANTILE",
        "QUANTILE_CONT",
        # scalar
        "ABS",
        "ROUND",
        "FLOOR",
        "CEIL",
        "CEILING",
        "COALESCE",
        "NULLIF",
        "GREATEST",
        "LEAST",
        "CAST",
        "TRY_CAST",
        "CASE",
        "IF",
        "LOWER",
        "UPPER",
        "TRIM",
        "LENGTH",
        "SUBSTRING",
        "CONCAT",
        "REPLACE",
        "SPLIT_PART",
        "STARTS_WITH",
        "POW",
        "POWER",
        "SQRT",
        "LN",
        "LOG",
        "MOD",
        # dates
        "CURRENT_DATE",
        "CURRENT_TIMESTAMP",
        "DATE_TRUNC",
        "TIMESTAMP_TRUNC",
        "DATETRUNC",
        "EXTRACT",
        "YEAR",
        "MONTH",
        "DAY",
        "DAYOFWEEK",
        "QUARTER",
        "WEEK",
        "DATEDIFF",
        "DATE_DIFF",
        "DATE_ADD",
        "DATE_SUB",
        "TIME_TO_STR",
        "STR_TO_TIME",
        "TS_OR_DS_TO_DATE",
        "TO_DATE",
        "DATE",
        "STR_TO_DATE",
        "TIMESTAMP_ADD",
        "TIMESTAMP_SUB",
        "TIMESTAMP_DIFF",
        "DATE_PART",
        # window
        "ROW_NUMBER",
        "RANK",
        "DENSE_RANK",
        "NTILE",
        "LAG",
        "LEAD",
        "FIRST_VALUE",
        "LAST_VALUE",
        "PERCENT_RANK",
        "CUME_DIST",
    }
)

FORBIDDEN_NODES = (
    exp.Into,
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.Merge,
    exp.Command,
    exp.Pragma,
    exp.Set,
    exp.Copy,
    exp.Attach,
    exp.Detach,
    exp.Install,
    exp.Use,
    exp.Transaction,
    exp.Commit,
    exp.Rollback,
    exp.LoadData,
)
# Operators (AND, =, NOT, BETWEEN, ...) subclass Func in sqlglot but are not callable functions.
OPERATOR_NODES = (exp.Connector, exp.Binary, exp.Unary, exp.Predicate)


@dataclass
class ValidatedQuery:
    sql: str
    tables: list[str]
    columns: list[str]
    masked_columns: list[str] = field(default_factory=list)
    limited_to: int | None = None


def _func_name(f: exp.Func) -> str:
    return (f.name if isinstance(f, exp.Anonymous) else f.sql_name()).upper()


def validate_sql(
    sql: str, principal: policies.Principal, *, max_rows: int = 500, dialect: str = "duckdb"
) -> ValidatedQuery:
    if not sql or not sql.strip():
        raise QueryRejected("SQL is empty")
    if len(sql) > MAX_SQL_LENGTH:
        raise QueryRejected(f"SQL exceeds {MAX_SQL_LENGTH} characters")
    try:
        statements = [s for s in sqlglot.parse(sql, read=dialect) if s is not None]
    except ParseError as e:
        raise QueryRejected("SQL could not be parsed", details={"error": str(e).splitlines()[0]}) from e
    if len(statements) != 1:
        raise QueryRejected("Exactly one SQL statement is allowed", details={"statements": len(statements)})
    tree = statements[0]

    if not isinstance(tree, exp.Query):
        raise QueryRejected(
            "Only read-only SELECT queries are allowed", details={"statement_type": type(tree).__name__}
        )
    for node in tree.walk():
        if isinstance(node, FORBIDDEN_NODES):
            raise QueryRejected(
                "Write or administrative operations are not allowed",
                details={"operation": type(node).__name__},
            )

    cte_names = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    tables: set[str] = set()
    for t in tree.find_all(exp.Table):
        if not isinstance(t.this, exp.Identifier):
            raise QueryRejected(
                "Table functions and file readers are not allowed",
                details={"expression": t.sql(dialect=dialect)[:120]},
            )
        if t.args.get("db") or t.args.get("catalog"):
            raise QueryRejected("Schema-qualified table names are not allowed", details={"table": t.sql()})
        name = t.name.lower()
        if name in cte_names:
            continue
        if name not in DATASETS:
            raise QueryRejected(f"Unknown dataset '{name}'", details={"allowed": sorted(DATASETS)})
        if not policies.can_read_table(principal.role, name):
            raise PermissionDenied(
                f"Role '{principal.role}' may not read dataset '{name}'",
                details={"table": name, "role": principal.role},
            )
        tables.add(name)

    for f in tree.find_all(exp.Func):
        if isinstance(f, OPERATOR_NODES):
            continue
        name = _func_name(f)
        if name not in ALLOWED_FUNCTIONS:
            raise QueryRejected(f"Function '{name.lower()}' is not allowed")

    columns = {c.name.lower() for c in tree.find_all(exp.Column) if c.name}
    denied, masked = [], []
    for table in tables:
        for col in policies.sensitive_columns(table):
            if col in columns:
                rule = policies.column_rule(principal.role, table, col)
                if rule == "deny":
                    denied.append(f"{table}.{col}")
                elif rule == "mask":
                    masked.append(f"{table}.{col}")
    if denied:
        raise PermissionDenied(
            f"Role '{principal.role}' may not access sensitive columns: {', '.join(denied)}",
            details={"columns": denied, "role": principal.role},
        )

    limit_node = tree.args.get("limit")
    current = None
    if limit_node is not None and isinstance(limit_node.expression, exp.Literal):
        current = int(limit_node.expression.this)
    if current is None or current > max_rows:
        if isinstance(tree, exp.Select):
            tree = tree.limit(max_rows)
        else:
            tree = exp.select("*").from_(tree.subquery("q")).limit(max_rows)

    return ValidatedQuery(
        sql=tree.sql(dialect=dialect),
        tables=sorted(tables),
        columns=sorted(columns),
        masked_columns=sorted(masked),
        limited_to=max_rows,
    )
