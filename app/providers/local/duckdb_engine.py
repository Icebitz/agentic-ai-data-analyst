"""Role-scoped DuckDB query engine.

Each role gets its own in-memory DuckDB database that only contains the tables the role may read,
with sensitive columns already masked or removed. After loading, external file access and
configuration changes are disabled. Column-level security is therefore structural: a query
cannot reference data that does not exist in the role's database, even if SQL validation missed
something.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import duckdb

from app.core.errors import ProviderError, QueryRejected, ToolTimeout
from app.providers.base import QueryResult
from app.providers.local.catalog import LocalCatalog, parquet_glob
from app.security import policies
from app.security.masking import mask_expression
from app.security.policies import Principal


class LocalDuckDBEngine:
    name = "duckdb"

    def __init__(self, catalog: LocalCatalog, curated_dir: Path):
        self.catalog = catalog
        self.curated_dir = curated_dir
        self._dbs: dict[str, duckdb.DuckDBPyConnection] = {}
        self._lock = threading.Lock()

    def _build(self, role: str) -> duckdb.DuckDBPyConnection:
        con = duckdb.connect(":memory:")
        for table in self.catalog.list_tables():
            name = table["name"]
            if not policies.can_read_table(role, name):
                continue
            projection = []
            for col in table["columns"]:
                rule = policies.column_rule(role, name, col["name"])
                if rule == "allow":
                    projection.append(f'"{col["name"]}"')
                elif rule == "mask":
                    projection.append(f'{mask_expression(col["name"])} AS "{col["name"]}"')
            glob = parquet_glob(self.curated_dir, name)
            con.execute(
                f'CREATE TABLE "{name}" AS SELECT {", ".join(projection)} '
                f"FROM read_parquet('{glob}', hive_partitioning = true)"
            )
        con.execute("SET enable_external_access = false")
        con.execute("SET lock_configuration = true")
        return con

    def _db(self, role: str) -> duckdb.DuckDBPyConnection:
        with self._lock:
            if role not in self._dbs:
                self._dbs[role] = self._build(role)
            return self._dbs[role]

    def reset(self) -> None:
        with self._lock:
            for con in self._dbs.values():
                con.close()
            self._dbs.clear()

    def execute(self, sql: str, principal: Principal, *, timeout: float, max_rows: int) -> QueryResult:
        cur = self._db(principal.role).cursor()
        timer = threading.Timer(timeout, cur.interrupt)
        started = time.perf_counter()
        timer.start()
        try:
            cur.execute(sql)
            columns = [d[0] for d in cur.description or []]
            rows = cur.fetchmany(max_rows + 1)
        except duckdb.InterruptException as e:
            raise ToolTimeout(f"Query exceeded {timeout:.0f}s timeout") from e
        except (
            duckdb.CatalogException,
            duckdb.BinderException,
            duckdb.ParserException,
            duckdb.PermissionException,
        ) as e:
            raise QueryRejected(
                "Query failed validation in the engine", details={"error": str(e)[:300]}
            ) from e
        except duckdb.Error as e:
            raise ProviderError("Query execution failed", details={"error": str(e)[:300]}) from e
        finally:
            timer.cancel()
            cur.close()
        truncated = len(rows) > max_rows
        rows = [list(r) for r in rows[:max_rows]]
        return QueryResult(
            columns=columns,
            rows=rows,
            row_count=len(rows),
            truncated=truncated,
            elapsed_ms=int((time.perf_counter() - started) * 1000),
            engine=self.name,
        )
