from __future__ import annotations

import csv
from pathlib import Path
from typing import Any


class LocalExportStorage:
    def __init__(self, exports_dir: Path):
        self.exports_dir = exports_dir

    def write_csv(self, export_id: str, columns: list[str], rows: list[list[Any]]) -> str:
        self.exports_dir.mkdir(parents=True, exist_ok=True)
        path = self.exports_dir / f"{export_id}.csv"
        with path.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(columns)
            w.writerows(rows)
        return str(path)

    def read_bytes(self, location: str) -> bytes:
        return Path(location).read_bytes()

    def download_url(self, location: str) -> str:
        return f"/api/exports/{Path(location).stem}/download"
