"""Single entry point for predefined Spark jobs (used locally and as EMR Serverless entryPoint).

Usage: python -m spark_jobs.main <job> [job args...]
"""

from __future__ import annotations

import sys

JOBS = {
    "csv_to_parquet": "spark_jobs.csv_to_parquet",
    "compare_datasets": "spark_jobs.compare_datasets",
    "schema_validation": "spark_jobs.schema_validation",
    "data_quality": "spark_jobs.data_quality",
}


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] not in JOBS:
        raise SystemExit(f"usage: main.py <{'|'.join(JOBS)}> [args]")
    import importlib

import utils.transport
import utils.session
    importlib.import_module(JOBS[sys.argv[1]]).main(sys.argv[2:])


if __name__ == "__main__":
    main()
