"""CSV -> Parquet conversion with cleaning, typing and year/month partitioning."""

from __future__ import annotations

import argparse

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from spark_jobs.common import PARTITIONED, PRIMARY_KEYS, RAW_SCHEMAS, spark_session, write_json


def clean(df: DataFrame, table: str) -> DataFrame:
    """Trim strings, normalise categorical casing and drop rows without a primary key.

    Duplicates and value changes are *not* fixed here: they are reported by the quality and
    comparison jobs so a human can decide on remediation.
    """
    for field in df.schema.fields:
        if field.dataType.simpleString() == "string":
            df = df.withColumn(field.name, F.trim(F.col(field.name)))
    for col in ("status", "channel", "segment", "payment_method", "payment_type"):
        if col in df.columns:
            df = df.withColumn(col, F.lower(F.col(col)))
    return df.where(F.col(PRIMARY_KEYS[table]).isNotNull())


def add_partitions(df: DataFrame) -> DataFrame:
    ts = F.to_timestamp(F.col("transaction_ts").cast("string"))
    return df.withColumn("year", F.year(ts)).withColumn("month", F.month(ts))


def run(input_dir: str, output_dir: str, tables: list[str], output: str | None) -> dict:
    spark = spark_session("csv_to_parquet")
    summary = {}
    for table in tables:
        df = spark.read.csv(
            f"{input_dir}/{table}.csv", header=True, schema=RAW_SCHEMAS[table], mode="PERMISSIVE"
        )
        raw_count = df.count()
        df = clean(df, table)
        writer = df.write.mode("overwrite")
        if table in PARTITIONED:
            df = add_partitions(df)
            writer = df.repartition("year", "month").write.mode("overwrite").partitionBy("year", "month")
        else:
            writer = df.coalesce(1).write.mode("overwrite")
        writer.parquet(f"{output_dir}/{table}")
        summary[table] = {
            "raw_rows": raw_count,
            "written_rows": df.count(),
            "partitioned_by": ["year", "month"] if table in PARTITIONED else [],
        }
    result = {"job": "csv_to_parquet", "status": "succeeded", "tables": summary}
    if output:
        write_json(result, output)
    return result


def main(argv: list[str] | None = None) -> dict:
    p = argparse.ArgumentParser()
    p.add_argument("--input-dir", required=True)
    p.add_argument("--output-dir", required=True)
    p.add_argument("--tables", nargs="+", default=list(RAW_SCHEMAS))
    p.add_argument("--output")
    a = p.parse_args(argv)
    return run(a.input_dir, a.output_dir, a.tables, a.output)


if __name__ == "__main__":
    main()
