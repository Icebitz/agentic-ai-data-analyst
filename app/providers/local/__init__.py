from __future__ import annotations

from app.core.config import ROOT_DIR, Settings
from app.providers.base import Providers
from app.providers.local.catalog import LocalCatalog
from app.providers.local.duckdb_engine import LocalDuckDBEngine
from app.providers.local.spark_runner import LocalSparkRunner
from app.providers.local.storage import LocalExportStorage


def build_local_providers(settings: Settings) -> Providers:
    catalog = LocalCatalog(settings.catalog_path)
    return Providers(
        mode="local",
        catalog=catalog,
        query=LocalDuckDBEngine(catalog, settings.curated_dir),
        spark=LocalSparkRunner(ROOT_DIR, settings.curated_dir, settings.reports_dir),
        storage=LocalExportStorage(settings.exports_dir),
    )
