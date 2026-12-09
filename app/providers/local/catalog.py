"""Local metadata catalog (data/catalog.json), the local stand-in for the Glue Data Catalog."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb

from app.core.errors import NotFound, ProviderError
from app.models.datasets import DATASETS


def parquet_glob(curated_dir: Path, table: str) -> str:
    return str(curated_dir / table / "**" / "*.parquet")


def build_catalog(curated_dir: Path, catalog_path: Path) -> dict[str, Any]:
    """Discover physical schemas from the curated Parquet files and merge governance metadata."""
    con = duckdb.connect()
    tables = {}
    for name, ds in DATASETS.items():
        glob = parquet_glob(curated_dir, name)
        src = f"read_parquet('{glob}', hive_partitioning = true)"
        cols = con.execute(f"DESCRIBE SELECT * FROM {src}").fetchall()
        rows = con.execute(f"SELECT COUNT(*) FROM {src}").fetchone()[0]
        files = list((curated_dir / name).rglob("*.parquet"))
        tables[name] = {
            "name": name,
            "description": ds.description,
            "domain": ds.domain,
            "primary_key": ds.primary_key,
            "partition_keys": list(ds.partition_keys),
            "format": "parquet",
            "location": f"curated/{name}",
            "row_count": rows,
            "file_count": len(files),
            "size_bytes": sum(f.stat().st_size for f in files),
            "columns": [
                {
                    "name": c[0],
                    "type": c[1],
                    "nullable": c[2] == "YES",
                    "sensitivity": ds.tags.get(c[0]),
                    "description": ds.column_docs.get(c[0]),
                    "partition_key": c[0] in ds.partition_keys,
                }
                for c in cols
            ],
        }
    catalog = {"generated_at": datetime.now(UTC).isoformat(), "tables": tables}
    catalog_path.write_text(json.dumps(catalog, indent=2))
    return catalog


class LocalCatalog:
    def __init__(self, catalog_path: Path):
        self.path = catalog_path
        self._cache: dict[str, Any] | None = None
        self._mtime = 0.0

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            raise ProviderError("Local catalog not found. Run `make data` to generate datasets.")
        mtime = self.path.stat().st_mtime
        if self._cache is None or mtime != self._mtime:
            self._cache = json.loads(self.path.read_text())["tables"]
            self._mtime = mtime
        return self._cache

    def list_tables(self) -> list[dict[str, Any]]:
        return list(self._load().values())

    def get_table(self, name: str) -> dict[str, Any]:
        tables = self._load()
        if name not in tables:
            raise NotFound(f"Dataset '{name}' not found", details={"available": sorted(tables)})
        return tables[name]
