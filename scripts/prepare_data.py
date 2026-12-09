"""End-to-end local data preparation:

  1. generate deterministic raw CSV extracts       (scripts/generate_data.py)
  2. curate CSV -> partitioned Parquet             (PySpark job, or pyarrow fallback without a JVM)
  3. build the local metadata catalog              (data/catalog.json)

Usage: python -m scripts.prepare_data [--engine auto|spark|arrow]
"""

from __future__ import annotations

import argparse
import json
import shutil
import time

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from app.core.config import ROOT_DIR, get_settings
from app.providers.local.catalog import build_catalog
from app.providers.local.spark_runner import LocalSparkRunner
from scripts.generate_data import generate, write_raw

PARTITIONED = {"transactions", "transactions_v2"}


def curate_with_arrow(frames: dict[str, pd.DataFrame], curated_dir) -> None:
    for name, df in frames.items():
        out = curated_dir / name
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        df = df.copy()
        for col in df.columns:
            if pd.api.types.is_datetime64_any_dtype(df[col]):
                df[col] = df[col].astype("datetime64[us]")
        if name in PARTITIONED:
            ts = pd.to_datetime(df["transaction_ts"])
            df["year"], df["month"] = ts.dt.year.astype("int32"), ts.dt.month.astype("int32")
            pq.write_to_dataset(
                pa.Table.from_pandas(df, preserve_index=False), out, partition_cols=["year", "month"]
            )
        else:
            pq.write_table(pa.Table.from_pandas(df, preserve_index=False), out / "part-00000.parquet")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--engine", choices=["auto", "spark", "arrow"], default="auto")
    args = p.parse_args()
    s = get_settings()
    started = time.perf_counter()

    frames, manifest = generate(s.random_seed)
    write_raw(frames, manifest, s.data_dir)

    engine = args.engine
    if engine == "auto":
        engine = "spark" if LocalSparkRunner.available() else "arrow"
    if engine == "spark":
        runner = LocalSparkRunner(ROOT_DIR, s.curated_dir, s.reports_dir)
        runner.run(
            "csv_to_parquet",
            ["--input-dir", str(s.raw_dir), "--output-dir", str(s.curated_dir)],
            timeout=s.spark_job_timeout_seconds,
        )
    else:
        curate_with_arrow(frames, s.curated_dir)

    catalog = build_catalog(s.curated_dir, s.catalog_path)
    print(
        json.dumps(
            {
                "status": "ok",
                "curation_engine": engine,
                "tables": {k: v["row_count"] for k, v in catalog["tables"].items()},
                "seconds": round(time.perf_counter() - started, 1),
            }
        )
    )


if __name__ == "__main__":
    main()
