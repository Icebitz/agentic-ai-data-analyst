"""Provider interfaces. Agents, MCP tools and the API depend only on these protocols;
`get_providers()` selects local or AWS implementations from EXECUTION_MODE."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Literal, Protocol

from app.security.policies import Principal


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    elapsed_ms: int
    engine: str
    bytes_scanned: int | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    def records(self) -> list[dict[str, Any]]:
        return [dict(zip(self.columns, r, strict=True)) for r in self.rows]


class Catalog(Protocol):
    def list_tables(self) -> list[dict[str, Any]]: ...
    def get_table(self, name: str) -> dict[str, Any]: ...


class QueryEngine(Protocol):
    name: str

    def execute(self, sql: str, principal: Principal, *, timeout: float, max_rows: int) -> QueryResult: ...


class SparkRunner(Protocol):
    def run(self, job: str, args: list[str], *, timeout: float) -> dict[str, Any]: ...

    def dataset_uri(self, table: str) -> str: ...

    def data_root(self, zone: Literal["raw", "curated"]) -> str: ...


class ExportStorage(Protocol):
    def write_csv(self, export_id: str, columns: list[str], rows: list[list[Any]]) -> str: ...
    def read_bytes(self, location: str) -> bytes: ...
    def download_url(self, location: str) -> str: ...


@dataclass
class Providers:
    mode: str
    catalog: Catalog
    query: QueryEngine
    spark: SparkRunner
    storage: ExportStorage


@lru_cache
def get_providers() -> Providers:
    from app.core.config import get_settings

    settings = get_settings()
    if settings.execution_mode == "aws":
        from app.providers.aws import build_aws_providers

        return build_aws_providers(settings)
    from app.providers.local import build_local_providers

    return build_local_providers(settings)
