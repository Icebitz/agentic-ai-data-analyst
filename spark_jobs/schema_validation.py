"""Validate a Parquet dataset against its expected contract (from common.RAW_SCHEMAS)."""

from __future__ import annotations

import argparse

from spark_jobs.common import RAW_SCHEMAS, spark_session, write_json


def run(dataset: str, contract: str, output: str | None) -> dict:
    spark = spark_session("schema_validation")
    df = spark.read.parquet(dataset)
    actual = {f.name: f.dataType.simpleString() for f in df.schema.fields if f.name not in ("year", "month")}
    expected = {f.name: f.dataType.simpleString() for f in RAW_SCHEMAS[contract].fields}
    missing = sorted(set(expected) - set(actual))
    unexpected = sorted(set(actual) - set(expected))
    mismatched = {
        c: {"expected": expected[c], "actual": actual[c]}
        for c in expected
        if c in actual and expected[c] != actual[c]
    }
    result = {
        "job": "schema_validation",
        "status": "succeeded",
        "dataset": dataset,
        "contract": contract,
        "valid": not (missing or unexpected or mismatched),
        "missing_columns": missing,
        "unexpected_columns": unexpected,
        "type_mismatches": mismatched,
    }
    if output:
        write_json(result, output)
    return result


def main(argv: list[str] | None = None) -> dict:
    p = argparse.ArgumentParser()
    p.add_argument("--dataset", required=True)
    p.add_argument("--contract", required=True, choices=sorted(RAW_SCHEMAS))
    p.add_argument("--output")
    a = p.parse_args(argv)
    return run(a.dataset, a.contract, a.output)


if __name__ == "__main__":
    main()
