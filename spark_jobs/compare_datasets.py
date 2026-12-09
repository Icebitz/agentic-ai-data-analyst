"""Compare a baseline dataset with a candidate: missing/extra keys, duplicates, value changes,
null drift and schema differences."""

from __future__ import annotations

import argparse

from pyspark.sql import functions as F

from spark_jobs.common import spark_session, write_json


def run(
    base: str, candidate: str, key: str, output: str | None, tolerance: float = 0.005, sample_size: int = 10
) -> dict:
    spark = spark_session("compare_datasets")
    a = spark.read.parquet(base)
    b = spark.read.parquet(candidate)
    a_types = dict(a.dtypes)
    b_types = dict(b.dtypes)
    common = [c for c in a.columns if c in b_types and c != key and c not in ("year", "month")]

    dup_keys = b.groupBy(key).count().where("count > 1")
    dup_key_count = dup_keys.count()
    dup_extra_rows = dup_keys.agg(F.sum(F.col("count") - 1)).collect()[0][0] or 0

    b_dedup = b.dropDuplicates([key])
    missing = a.join(b_dedup, key, "left_anti")
    extra = b_dedup.join(a, key, "left_anti")

    joined = a.alias("a").join(b_dedup.alias("b"), key, "inner")
    changes: dict[str, dict] = {}
    for col in common:
        ca, cb = F.col(f"a.{col}"), F.col(f"b.{col}")
        if a_types[col] != b_types[col]:
            # Type drift is reported in `schema`; compare values in the baseline type.
            cb = cb.cast(a_types[col])
        if a_types[col] in ("double", "float", "bigint", "int"):
            diff = F.abs(ca.cast("double") - cb.cast("double")) > tolerance
        else:
            diff = ca.cast("string") != cb.cast("string")
        null_introduced = ca.isNotNull() & cb.isNull()
        row = joined.agg(
            F.sum(F.when(diff, 1).otherwise(0)).alias("changed"),
            F.sum(F.when(null_introduced, 1).otherwise(0)).alias("nulls_introduced"),
        ).collect()[0]
        if row["changed"] or row["nulls_introduced"]:
            changes[col] = {
                "changed": int(row["changed"] or 0),
                "nulls_introduced": int(row["nulls_introduced"] or 0),
            }

    result = {
        "job": "compare_datasets",
        "status": "succeeded",
        "base": base,
        "candidate": candidate,
        "key": key,
        "row_counts": {"base": a.count(), "candidate": b.count()},
        "missing_in_candidate": missing.count(),
        "extra_in_candidate": extra.count(),
        "duplicate_keys_in_candidate": dup_key_count,
        "duplicate_extra_rows_in_candidate": int(dup_extra_rows),
        "column_changes": changes,
        "schema": {
            "removed_columns": sorted(set(a_types) - set(b_types)),
            "added_columns": sorted(set(b_types) - set(a_types)),
            "type_changes": {
                c: f"{a_types[c]} -> {b_types[c]}"
                for c in a_types
                if c in b_types and a_types[c] != b_types[c]
            },
        },
        "samples": {
            "missing_keys": [r[key] for r in missing.select(key).orderBy(key).limit(sample_size).collect()],
            "duplicate_keys": [
                r[key] for r in dup_keys.select(key).orderBy(key).limit(sample_size).collect()
            ],
        },
    }
    if output:
        write_json(result, output)
    return result


def main(argv: list[str] | None = None) -> dict:
    p = argparse.ArgumentParser()
    p.add_argument("--base", required=True)
    p.add_argument("--candidate", required=True)
    p.add_argument("--key", default="transaction_id")
    p.add_argument("--output")
    a = p.parse_args(argv)
    return run(a.base, a.candidate, a.key, a.output)


if __name__ == "__main__":
    main()
