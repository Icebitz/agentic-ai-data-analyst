"""Glue Data Catalog adapter. Physical schema comes from Glue; governance metadata (descriptions,
sensitivity tags, primary keys) comes from the same dataset registry as local mode."""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

from app.core.errors import NotFound, ProviderError
from app.core.logging import log
from app.models.datasets import DATASETS
from app.providers.aws.session import AwsSessions, split_s3_uri

logger = logging.getLogger("aws.glue")

# Hive/Glue type names -> the DuckDB-style names used in local mode, so drift reports match.
_TYPE_MAP = {
    "string": "VARCHAR",
    "varchar": "VARCHAR",
    "char": "VARCHAR",
    "int": "INTEGER",
    "integer": "INTEGER",
    "bigint": "BIGINT",
    "smallint": "SMALLINT",
    "tinyint": "TINYINT",
    "double": "DOUBLE",
    "float": "FLOAT",
    "boolean": "BOOLEAN",
    "date": "DATE",
    "timestamp": "TIMESTAMP",
}


def normalize_type(glue_type: str) -> str:
    t = glue_type.strip().lower()
    if m := re.fullmatch(r"decimal\((\d+),\s*(\d+)\)", t):
        return f"DECIMAL({m[1]},{m[2]})"
    base = t.split("(")[0]
    return _TYPE_MAP.get(base, t.upper())


class GlueCatalog:
    def __init__(
        self,
        sessions: AwsSessions,
        database: str,
        *,
        cache_seconds: int = 900,
        count_rows: Callable[[str], int] | None = None,
    ):
        self.sessions = sessions
        self.database = database
        self.cache_seconds = cache_seconds
        self.count_rows = count_rows
        self._tables: dict[str, dict[str, Any]] | None = None
        self._loaded_at = 0.0
        self._lock = threading.RLock()

    def _s3_stats(self, location: str) -> tuple[int, int]:
        try:
            bucket, prefix = split_s3_uri(location)
            files = size = 0
            pages = (
                self.sessions.client("s3")
                .get_paginator("list_objects_v2")
                .paginate(Bucket=bucket, Prefix=prefix)
            )
            for page in pages:
                for obj in page.get("Contents", []):
                    if obj["Key"].endswith(".parquet"):
                        files += 1
                        size += obj["Size"]
            return files, size
        except (ValueError, ClientError, BotoCoreError) as e:
            log(logger, logging.WARNING, "s3 stats unavailable", location=location, error=type(e).__name__)
            return 0, 0

    def _describe(self, t: dict[str, Any]) -> dict[str, Any]:
        name = t["Name"]
        ds = DATASETS[name]
        sd = t.get("StorageDescriptor", {})
        partition_names = {c["Name"] for c in t.get("PartitionKeys", [])}
        location = sd.get("Location", "")
        files, size = self._s3_stats(location)
        record_count = t.get("Parameters", {}).get("recordCount")
        return {
            "name": name,
            "description": ds.description,
            "domain": ds.domain,
            "primary_key": ds.primary_key,
            "partition_keys": [c["Name"] for c in t.get("PartitionKeys", [])],
            "format": "parquet"
            if "parquet" in sd.get("InputFormat", "").lower()
            else sd.get("InputFormat", "unknown"),
            "location": location,
            "row_count": int(record_count) if record_count is not None else None,
            "file_count": files,
            "size_bytes": size,
            "columns": [
                {
                    "name": c["Name"],
                    "type": normalize_type(c["Type"]),
                    "nullable": True,
                    "sensitivity": ds.tags.get(c["Name"]),
                    "description": ds.column_docs.get(c["Name"]) or c.get("Comment"),
                    "partition_key": c["Name"] in partition_names,
                }
                for c in [*sd.get("Columns", []), *t.get("PartitionKeys", [])]
            ],
        }

    def _load(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            if self._tables is not None and time.monotonic() - self._loaded_at < self.cache_seconds:
                return self._tables
            try:
                pages = (
                    self.sessions.client("glue")
                    .get_paginator("get_tables")
                    .paginate(DatabaseName=self.database)
                )
                tables = {
                    t["Name"]: self._describe(t)
                    for page in pages
                    for t in page["TableList"]
                    if t["Name"] in DATASETS
                }
            except (ClientError, BotoCoreError) as e:
                raise ProviderError("Glue Data Catalog unavailable", details={"error": str(e)[:300]}) from e
            self._tables, self._loaded_at = tables, time.monotonic()
            # Row counts need the query engine, which itself reads this catalog: fill them in after caching.
            if self.count_rows:
                for name, table in tables.items():
                    if table["row_count"] is None:
                        try:
                            table["row_count"] = self.count_rows(name)
                        except Exception as e:  # noqa: BLE001
                            log(
                                logger,
                                logging.WARNING,
                                "row count unavailable",
                                table=name,
                                error=type(e).__name__,
                            )
            return tables

    def list_tables(self) -> list[dict[str, Any]]:
        return list(self._load().values())

    def get_table(self, name: str) -> dict[str, Any]:
        tables = self._load()
        if name not in tables:
            raise NotFound(f"Dataset '{name}' not found", details={"available": sorted(tables)})
        return tables[name]
