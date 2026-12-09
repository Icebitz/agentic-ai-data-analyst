"""Athena query engine.

Security model (mirrors the role-scoped DuckDB engine): after the SQL validator accepts a query,
every dataset reference is rewritten into a role-scoped subquery that only projects permitted
columns, with masked columns replaced by masking expressions. Denied columns therefore do not
exist for the query, independent of what the SQL references. Optionally, queries run under a
per-role IAM identity so Lake Formation grants enforce the same boundary on the AWS side.

Cost controls: the workgroup's BytesScannedCutoffPerQuery (Terraform) caps every query; this
engine adds a client-side timeout that calls StopQueryExecution.
"""

from __future__ import annotations

import contextlib
import time
from collections.abc import Callable
from typing import Any

import sqlglot
from botocore.exceptions import BotoCoreError, ClientError
from sqlglot import exp

from app.core.errors import PermissionDenied, ProviderError, QueryRejected, ToolTimeout
from app.models.datasets import DATASETS
from app.providers.base import QueryResult
from app.security import policies
from app.security.masking import mask_expression
from app.security.policies import Principal

_INT_TYPES = {"tinyint", "smallint", "integer", "int", "bigint"}
_FLOAT_TYPES = {"double", "float", "real"}
_TERMINAL = {"SUCCEEDED", "FAILED", "CANCELLED"}
_ATHENA_USER_ERROR = 2


def scope_query(
    sql: str, role: str, columns_for: Callable[[str], list[str]], *, database: str, read: str = "duckdb"
) -> str:
    """Rewrite dataset references into role-scoped projections and emit Trino SQL for Athena."""
    try:
        tree = sqlglot.parse_one(sql, read=read)
    except sqlglot.errors.ParseError as e:
        raise QueryRejected("SQL could not be parsed", details={"error": str(e).splitlines()[0]}) from e
    cte_names = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    for table in list(tree.find_all(exp.Table)):
        name = table.name.lower()
        if name in cte_names:
            continue
        if table.args.get("db") or table.args.get("catalog") or name not in DATASETS:
            raise QueryRejected("Only unqualified dataset names are allowed", details={"table": table.sql()})
        if not policies.can_read_table(role, name):
            raise PermissionDenied(
                f"Role '{role}' may not read dataset '{name}'", details={"table": name, "role": role}
            )
        projection = []
        for col in columns_for(name):
            rule = policies.column_rule(role, name, col)
            if rule == "allow":
                projection.append(f'"{col}"')
            elif rule == "mask":
                projection.append(f'{mask_expression(col, "trino")} AS "{col}"')
        inner = sqlglot.parse_one(f'SELECT {", ".join(projection)} FROM "{database}"."{name}"', read="trino")
        alias = table.alias or table.name
        table.replace(
            exp.Subquery(this=inner, alias=exp.TableAlias(this=exp.to_identifier(alias, quoted=True)))
        )
    return tree.transform(_trino_percentiles).sql(dialect="trino")


def _trino_percentiles(node: exp.Expression) -> exp.Expression:
    """Athena has no exact percentile aggregates; map them to approx_percentile."""
    if isinstance(node, exp.Median):
        return exp.ApproxQuantile(this=node.this, quantile=exp.Literal.number(0.5))
    if isinstance(node, exp.PercentileCont | exp.Quantile) and node.args.get("expression") is not None:
        return exp.ApproxQuantile(this=node.this, quantile=node.expression)
    if isinstance(node, exp.WithinGroup) and isinstance(node.this, exp.PercentileCont):
        order = node.expression.expressions[0] if isinstance(node.expression, exp.Order) else None
        if order is not None:
            return exp.ApproxQuantile(this=order.this, quantile=node.this.this)
    return node


def _convert(value: str | None, type_name: str) -> Any:
    if value is None:
        return None
    t = type_name.lower()
    if t in _INT_TYPES:
        return int(value)
    if t in _FLOAT_TYPES or t.startswith("decimal"):
        return float(value)
    if t == "boolean":
        return value.lower() == "true"
    return value


def _client_error(e: ClientError | BotoCoreError) -> Exception:
    code = e.response.get("Error", {}).get("Code", "") if isinstance(e, ClientError) else ""
    message = str(e)[:300]
    if code == "AccessDeniedException":
        return PermissionDenied("AWS denied access (IAM / Lake Formation)", details={"error": message})
    if code == "InvalidRequestException":
        return QueryRejected("Athena rejected the query", details={"error": message})
    return ProviderError("Athena request failed", details={"error": message, "code": code})


class AthenaQueryEngine:
    name = "athena"

    def __init__(
        self,
        sessions: Any,
        columns_for: Callable[[str], list[str]],
        *,
        database: str,
        workgroup: str,
        catalog: str = "AwsDataCatalog",
        output_location: str | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.sessions = sessions
        self.columns_for = columns_for
        self.database = database
        self.workgroup = workgroup
        self.catalog = catalog
        self.output_location = output_location
        self._sleep = sleep

    def execute(self, sql: str, principal: Principal, *, timeout: float, max_rows: int) -> QueryResult:
        scoped = scope_query(sql, principal.role, self.columns_for, database=self.database)
        client = self.sessions.client("athena", principal.role)
        started = time.perf_counter()
        request: dict[str, Any] = {
            "QueryString": scoped,
            "QueryExecutionContext": {"Database": self.database, "Catalog": self.catalog},
            "WorkGroup": self.workgroup,
        }
        if self.output_location:
            request["ResultConfiguration"] = {"OutputLocation": self.output_location}
        try:
            qid = client.start_query_execution(**request)["QueryExecutionId"]
            stats = self._wait(client, qid, started + timeout, timeout)
            columns, rows, truncated = self._fetch(client, qid, max_rows)
        except (ClientError, BotoCoreError) as e:
            raise _client_error(e) from e
        return QueryResult(
            columns=columns,
            rows=rows,
            row_count=len(rows),
            truncated=truncated,
            elapsed_ms=int((time.perf_counter() - started) * 1000),
            engine=self.name,
            bytes_scanned=stats.get("DataScannedInBytes"),
            meta={"query_execution_id": qid, "engine_ms": stats.get("EngineExecutionTimeInMillis")},
        )

    def _wait(self, client: Any, qid: str, deadline: float, timeout: float) -> dict[str, Any]:
        delay = 0.2
        while True:
            execution = client.get_query_execution(QueryExecutionId=qid)["QueryExecution"]
            status = execution["Status"]
            state = status["State"]
            if state in _TERMINAL:
                break
            if time.perf_counter() + delay > deadline:
                with contextlib.suppress(ClientError, BotoCoreError):
                    client.stop_query_execution(QueryExecutionId=qid)
                raise ToolTimeout(
                    f"Athena query exceeded {timeout:.0f}s timeout", details={"query_execution_id": qid}
                )
            self._sleep(delay)
            delay = min(delay * 1.5, 2.0)
        if state == "SUCCEEDED":
            return execution.get("Statistics", {})
        reason = status.get("StateChangeReason", state)[:300]
        if status.get("AthenaError", {}).get("ErrorCategory") == _ATHENA_USER_ERROR:
            raise QueryRejected(
                "Athena rejected the query", details={"error": reason, "query_execution_id": qid}
            )
        raise ProviderError(
            f"Athena query {state.lower()}", details={"error": reason, "query_execution_id": qid}
        )

    def _fetch(self, client: Any, qid: str, max_rows: int) -> tuple[list[str], list[list[Any]], bool]:
        columns: list[str] = []
        types: list[str] = []
        rows: list[list[Any]] = []
        first = True
        for page in client.get_paginator("get_query_results").paginate(
            QueryExecutionId=qid, PaginationConfig={"PageSize": 1000}
        ):
            result = page["ResultSet"]
            if not columns:
                info = result["ResultSetMetadata"]["ColumnInfo"]
                columns = [c["Name"] for c in info]
                types = [c["Type"] for c in info]
            data = result.get("Rows", [])
            if first:
                data = data[1:]  # the first row of a SELECT result is the header
                first = False
            for r in data:
                values = [d.get("VarCharValue") for d in r["Data"]]
                rows.append([_convert(v, t) for v, t in zip(values, types, strict=True)])
                if len(rows) > max_rows:
                    return columns, rows[:max_rows], True
        return columns, rows, False
