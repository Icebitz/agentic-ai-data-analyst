"""The eight MCP tools. Input schemas come from the annotated signatures (validated by the MCP
SDK with Pydantic); outputs are `ToolResult` structured content."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field

from app.core.config import get_settings
from app.mcp.tools.runtime import ToolResult, governed
from app.security.policies import Principal
from app.services import analysis, datasets, exports, spark

DatasetName = Annotated[
    str,
    Field(description="Dataset name as returned by list_datasets", pattern=r"^[a-z][a-z0-9_]{1,63}$"),
]


@governed("list_datasets")
def _list_datasets(principal: Principal) -> dict[str, Any]:
    return {"datasets": datasets.list_datasets(principal)}


async def list_datasets() -> ToolResult:
    """List datasets the current user may access, with descriptions, row counts and keys."""
    return await _list_datasets()


@governed("get_dataset_schema")
def _get_schema(principal: Principal, dataset: str) -> dict[str, Any]:
    return datasets.get_schema(principal, dataset)


async def get_dataset_schema(dataset: DatasetName) -> ToolResult:
    """Get column names, types, sensitivity tags and access rules (allow/mask) for a dataset."""
    return await _get_schema(dataset=dataset)


@governed("execute_sql")
def _execute_sql(principal: Principal, sql: str, max_rows: int) -> dict[str, Any]:
    return datasets.execute_sql(principal, sql, max_rows=max_rows)


async def execute_sql(
    sql: Annotated[
        str,
        Field(
            description="A single read-only DuckDB SELECT over the approved datasets",
            min_length=8,
            max_length=5000,
        ),
    ],
    max_rows: Annotated[int, Field(ge=1, le=500, description="Maximum rows to return")] = 100,
) -> ToolResult:
    """Execute one validated, read-only SQL SELECT. Only approved datasets and functions are allowed;
    sensitive columns are masked or denied by policy. Revenue = SUM(amount) WHERE status = 'completed'."""
    return await _execute_sql(sql=sql, max_rows=max_rows)


@governed("run_spark_job", timeout=lambda: get_settings().spark_job_timeout_seconds)
def _run_spark(
    principal: Principal,
    job: str,
    dataset: str | None,
    base: str | None,
    candidate: str | None,
    contract: str | None,
) -> dict[str, Any]:
    params = {
        k: v
        for k, v in {"dataset": dataset, "base": base, "candidate": candidate, "contract": contract}.items()
        if v
    }
    return spark.run_spark_job(principal, job, params)


async def run_spark_job(
    job: Annotated[
        Literal["data_quality", "schema_validation", "compare_datasets", "csv_to_parquet"],
        Field(description="Predefined PySpark job"),
    ],
    dataset: DatasetName | None = None,
    base: DatasetName | None = None,
    candidate: DatasetName | None = None,
    contract: DatasetName | None = None,
) -> ToolResult:
    """Run a predefined, validated PySpark job (slower, for large-scale processing). Params:
    data_quality(dataset), schema_validation(dataset, contract), compare_datasets(base, candidate)."""
    return await _run_spark(job=job, dataset=dataset, base=base, candidate=candidate, contract=contract)


@governed("compare_datasets")
def _compare(principal: Principal, base: str, candidate: str) -> dict[str, Any]:
    return analysis.compare_datasets(principal, base, candidate)


async def compare_datasets(base: DatasetName, candidate: DatasetName) -> ToolResult:
    """Compare a baseline and candidate dataset by primary key: missing/extra/duplicate records,
    changed values, introduced nulls and schema drift."""
    return await _compare(base=base, candidate=candidate)


@governed("detect_schema_drift")
def _drift(principal: Principal, base: str, candidate: str) -> dict[str, Any]:
    return analysis.detect_schema_drift(principal, base, candidate)


async def detect_schema_drift(base: DatasetName, candidate: DatasetName) -> ToolResult:
    """Detect added, removed, renamed and type-changed columns between two datasets."""
    return await _drift(base=base, candidate=candidate)


@governed("get_data_quality_report")
def _quality(principal: Principal, dataset: str) -> dict[str, Any]:
    return analysis.data_quality_report(principal, dataset)


async def get_data_quality_report(dataset: DatasetName) -> ToolResult:
    """Data quality profile: nulls per column, duplicate keys, exact duplicates, validity checks, score."""
    return await _quality(dataset=dataset)


@governed("request_data_export")
def _export(principal: Principal, sql: str, reason: str) -> dict[str, Any]:
    return exports.request_export(principal, sql, reason)


async def request_data_export(
    sql: Annotated[
        str, Field(description="Read-only SELECT defining the export", min_length=8, max_length=5000)
    ],
    reason: Annotated[str, Field(description="Business justification", min_length=5, max_length=500)],
) -> ToolResult:
    """Request a CSV export of approved data. Sensitive or large exports require admin approval;
    viewers cannot export."""
    return await _export(sql=sql, reason=reason)


TOOLS = [
    list_datasets,
    get_dataset_schema,
    execute_sql,
    run_spark_job,
    compare_datasets,
    detect_schema_drift,
    get_data_quality_report,
    request_data_export,
]
TOOL_NAMES = [t.__name__ for t in TOOLS]
