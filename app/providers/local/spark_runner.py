"""Runs predefined PySpark jobs in a separate local process with a hard timeout."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from app.core.errors import ProviderError, ToolTimeout
from app.core.logging import new_id

_VERSION_RE = re.compile(r'version "(?P<major>\d+)')


def _java_major(binary: Path) -> int:
    try:
        proc = subprocess.run(
            [str(binary), "-version"], capture_output=True, text=True, timeout=5, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return 0
    match = _VERSION_RE.search(proc.stderr + proc.stdout)
    return int(match.group("major")) if match else 0


@lru_cache(maxsize=1)
def resolve_java_home() -> Path | None:
    """A JDK 17+ home, from JAVA_HOME, PATH, or a user install under ~/.jdk."""
    candidates: list[Path] = []
    if home := os.environ.get("JAVA_HOME"):
        candidates.append(Path(home))
    if java := shutil.which("java"):
        candidates.append(Path(java).resolve().parent.parent)
    for root in (Path.home() / ".jdk", Path("/usr/lib/jvm")):
        if root.is_dir():
            candidates.extend(path for path in sorted(root.iterdir()) if path.is_dir())
    seen: set[Path] = set()
    for home in candidates:
        if home in seen:
            continue
        seen.add(home)
        binary = home / "bin" / "java"
        if binary.is_file() and _java_major(binary) >= 17:
            return home
    return None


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
        return resolve_java_home() is not None

    def dataset_uri(self, table: str) -> str:
        return str(self.curated_dir / table)

    def data_root(self, zone: Literal["raw", "curated"]) -> str:
        return str(self.curated_dir if zone == "curated" else self.curated_dir.parent / "raw")

    def run(self, job: str, args: list[str], *, timeout: float) -> dict[str, Any]:
        java_home = resolve_java_home()
        if java_home is None:
            raise ProviderError(
                "Spark runtime unavailable. Install PySpark and a JDK, and set JAVA_HOME if it is not on PATH."
            )
        self.reports_dir.mkdir(parents=True, exist_ok=True)
        output = self.reports_dir / f"spark_{job}_{new_id('job')}.json"
        cmd = [sys.executable, "-m", "spark_jobs.main", job, *args, "--output", str(output)]
        env = os.environ.copy()
        env["JAVA_HOME"] = str(java_home)
        env["PATH"] = f"{java_home / 'bin'}{os.pathsep}{env.get('PATH', '')}"
        try:
            proc = subprocess.run(
                cmd, cwd=self.root_dir, capture_output=True, text=True, timeout=timeout, check=False, env=env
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
