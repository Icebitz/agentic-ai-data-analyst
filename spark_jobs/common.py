"""Shared helpers for PySpark jobs. Self-contained (no `app` imports) so the same files run
locally (spark local mode) and on EMR Serverless (s3:// paths)."""

from __future__ import annotations

import json
import os
from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql import types as T

RAW_SCHEMAS: dict[str, T.StructType] = {
    "customers": T.StructType(
        [
            T.StructField("customer_id", T.LongType()),
            T.StructField("full_name", T.StringType()),
            T.StructField("email", T.StringType()),
            T.StructField("phone", T.StringType()),
            T.StructField("country", T.StringType()),
            T.StructField("segment", T.StringType()),
            T.StructField("signup_date", T.DateType()),
        ]
    ),
    "products": T.StructType(
        [
            T.StructField("product_id", T.LongType()),
            T.StructField("product_name", T.StringType()),
            T.StructField("category", T.StringType()),
            T.StructField("unit_price", T.DoubleType()),
            T.StructField("launched_date", T.DateType()),
        ]
    ),
    "orders": T.StructType(
        [
            T.StructField("order_id", T.LongType()),
            T.StructField("customer_id", T.LongType()),
            T.StructField("order_date", T.DateType()),
            T.StructField("channel", T.StringType()),
            T.StructField("status", T.StringType()),
        ]
    ),
    "transactions": T.StructType(
        [
            T.StructField("transaction_id", T.StringType()),
            T.StructField("order_id", T.LongType()),
            T.StructField("customer_id", T.LongType()),
            T.StructField("product_id", T.LongType()),
            T.StructField("quantity", T.LongType()),
            T.StructField("unit_price", T.DoubleType()),
            T.StructField("amount", T.DoubleType()),
            T.StructField("currency", T.StringType()),
            T.StructField("payment_method", T.StringType()),
            T.StructField("card_last4", T.StringType()),
            T.StructField("status", T.StringType()),
            T.StructField("transaction_ts", T.TimestampType()),
        ]
    ),
    # The new pipeline's (intentionally drifted) contract.
    "transactions_v2": T.StructType(
        [
            T.StructField("transaction_id", T.StringType()),
            T.StructField("order_id", T.LongType()),
            T.StructField("customer_id", T.LongType()),
            T.StructField("product_id", T.LongType()),
            T.StructField("quantity", T.StringType()),
            T.StructField("unit_price", T.DoubleType()),
            T.StructField("amount", T.DoubleType()),
            T.StructField("payment_type", T.StringType()),
            T.StructField("card_last4", T.StringType()),
            T.StructField("status", T.StringType()),
            T.StructField("transaction_ts", T.StringType()),
            T.StructField("discount_amount", T.DoubleType()),
        ]
    ),
}

PRIMARY_KEYS = {
    "customers": "customer_id",
    "products": "product_id",
    "orders": "order_id",
    "transactions": "transaction_id",
    "transactions_v2": "transaction_id",
}
PARTITIONED = {"transactions", "transactions_v2"}


def spark_session(app_name: str) -> SparkSession:
    builder = SparkSession.builder.appName(app_name)
    if not os.environ.get("EMR_SERVERLESS") and not os.environ.get("SPARK_MASTER"):
        builder = (
            builder.master("local[2]")
            .config("spark.ui.enabled", "false")
            .config("spark.sql.shuffle.partitions", "4")
            .config("spark.driver.memory", "1g")
            .config("spark.sql.session.timeZone", "UTC")
        )
    spark = builder.getOrCreate()
    spark.sparkContext.setLogLevel("ERROR")
    return spark


def write_json(result: dict, output: str) -> None:
    """Write a JSON result locally or to S3 (s3://bucket/key).

    S3 writes go through Spark's Hadoop FileSystem (EMRFS on EMR Serverless), so the job does not
    depend on boto3 being present in the Spark runtime image.
    """
    body = json.dumps(result, indent=2, default=str)
    if output.startswith("s3://"):
        from pyspark.sql import SparkSession

        spark = SparkSession.getActiveSession()
        if spark is None:
            raise RuntimeError("write_json to S3 requires an active SparkSession")
        jvm = spark.sparkContext._jvm
        path = jvm.org.apache.hadoop.fs.Path(output)
        fs = path.getFileSystem(spark.sparkContext._jsc.hadoopConfiguration())
        stream = fs.create(path, True)
        try:
            stream.write(bytearray(body.encode()))
        finally:
            stream.close()
    else:
        Path(output).parent.mkdir(parents=True, exist_ok=True)
        Path(output).write_text(body)
    print(body)
