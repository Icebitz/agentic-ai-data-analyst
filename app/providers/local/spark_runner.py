"""Runs predefined PySpark jobs in a separate local process with a hard timeout."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Literal

from app.core.errors import ProviderError, ToolTimeout
from app.core.logging import new_id


class LocalSparkRunner:
    def __init__(self, root_dir: Path, curated_dir: Path, reports_dir: Path):
        self.root_dir = root_dir
        self.curated_dir = curated_dir
        self.reports_dir = reports_dir

    @staticmethod
    def available() -> bool:
        try:
            import pyspark  # noqa: F401
        except ImportError:
            return False
        java_home = os.environ.get("JAVA_HOME")
        return bool(shutil.which("java") or (java_home and Path(java_home, "bin", "java").exists()))

    def dataset_uri(self, table: str) -> str:
        return str(self.curated_dir / table)

    def data_root(self, zone: Literal["raw", "curated"]) -> str:
        return str(self.curated_dir if zone == "curated" else self.curated_dir.parent / "raw")

    def run(self, job: str, args: list[str], *, timeout: float) -> dict[str, Any]:
        if not self.available():
            raise ProviderError("Spark runtime unavailable (requires pyspark and a Java 17+ JVM)")
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        output = self.reports_dir / f"spark_{job}_{new_id('job')}.json"
        cmd = [sys.executable, "-m", "spark_jobs.main", job, *args, "--output", str(output)]
        try:
            proc = subprocess.run(
                cmd, cwd=self.root_dir, capture_output=True, text=True, timeout=timeout, check=False
            )
        except subprocess.TimeoutExpired as e:
            raise ToolTimeout(f"Spark job '{job}' exceeded {timeout:.0f}s") from e
        if proc.returncode != 0 or not output.exists():
            raise ProviderError(f"Spark job '{job}' failed", details={"stderr": proc.stderr[-800:]})
        result = json.loads(output.read_text())
        result["report_path"] = (
            str(output.relative_to(self.root_dir)) if output.is_relative_to(self.root_dir) else str(output)
        )
        return result
