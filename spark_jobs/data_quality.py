"""Data quality report: completeness, uniqueness, duplicates and simple validity rules."""

from __future__ import annotations

import argparse

from pyspark.sql import functions as F

from spark_jobs.common import spark_session, write_json


def run(dataset: str, key: str, output: str | None) -> dict:
    spark = spark_session("data_quality")
    df = spark.read.parquet(dataset)
    total = df.count()
    cols = [c for c in df.columns if c not in ("year", "month")]
    agg = df.agg(*[F.sum(F.col(c).isNull().cast("int")).alias(c) for c in cols]).collect()[0]
    nulls = {c: int(agg[c] or 0) for c in cols}
    distinct_keys = df.select(key).distinct().count()
    dup_rows = total - df.dropDuplicates().count()
    checks = {}
    if "amount" in cols:
        checks["negative_amounts"] = df.where(F.col("amount") < 0).count()
    result = {
        "job": "data_quality",
        "status": "succeeded",
        "dataset": dataset,
        "row_count": total,
        "distinct_keys": distinct_keys,
        "duplicate_key_rows": total - distinct_keys,
        "exact_duplicate_rows": dup_rows,
        "null_counts": {c: n for c, n in nulls.items() if n},
        "validity_checks": checks,
    }
    if output:
        write_json(result, output)
    return result


def main(argv: list[str] | None = None) -> dict:
    p = argparse.ArgumentParser()
    p.add_argument("--dataset", required=True)
    p.add_argument("--key", required=True)
    p.add_argument("--output")
    a = p.parse_args(argv)
    return run(a.dataset, a.key, a.output)


if __name__ == "__main__":
    main()
