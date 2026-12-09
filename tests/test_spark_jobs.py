"""PySpark jobs (require a JVM). Also checks DuckDB-SQL and PySpark comparison paths agree."""

import pytest

from app.providers.local.spark_runner import LocalSparkRunner

pytestmark = [
    pytest.mark.spark,
    pytest.mark.skipif(not LocalSparkRunner.available(), reason="pyspark/JVM not available"),
]


@pytest.fixture(scope="module")
def spark_curated(data_dir, tmp_path_factory):
    from spark_jobs import csv_to_parquet

    out = tmp_path_factory.mktemp("spark_curated")
    result = csv_to_parquet.run(str(data_dir / "raw"), str(out), ["transactions", "transactions_v2"], None)
    assert result["tables"]["transactions"]["written_rows"] == 10_000
    assert (out / "transactions" / "year=2026").exists()  # partitioned by year/month
    return out


def test_spark_compare_matches_manifest(spark_curated, manifest):
    from spark_jobs import compare_datasets

    r = compare_datasets.run(
        str(spark_curated / "transactions"), str(spark_curated / "transactions_v2"), "transaction_id", None
    )
    i = manifest["transactions_v2_issues"]
    assert r["missing_in_candidate"] == i["missing_records"]
    assert r["duplicate_extra_rows_in_candidate"] == i["duplicate_records"]
    assert r["column_changes"]["amount"]["changed"] == i["changed_amounts"]
    assert "transaction_ts" not in r["column_changes"]  # type drift is not misreported as value changes
    assert set(r["schema"]["type_changes"]) == {"quantity", "transaction_ts"}


def test_spark_quality_and_schema_validation(spark_curated, manifest):
    from spark_jobs import data_quality, schema_validation

    q = data_quality.run(str(spark_curated / "transactions_v2"), "transaction_id", None)
    assert q["duplicate_key_rows"] == manifest["transactions_v2_issues"]["duplicate_records"]
    s = schema_validation.run(str(spark_curated / "transactions_v2"), "transactions", None)
    assert not s["valid"] and "currency" in s["missing_columns"]
    ok = schema_validation.run(str(spark_curated / "transactions"), "transactions", None)
    assert ok["valid"]


def test_duckdb_and_spark_paths_agree(spark_curated, analyst):
    from app.services.analysis import compare_datasets as sql_compare
    from spark_jobs import compare_datasets

    spark = compare_datasets.run(
        str(spark_curated / "transactions"), str(spark_curated / "transactions_v2"), "transaction_id", None
    )
    sql = sql_compare(analyst, "transactions", "transactions_v2")
    for k in ("missing_in_candidate", "extra_in_candidate", "duplicate_keys_in_candidate"):
        assert spark[k] == sql[k]
    assert spark["column_changes"] == sql["column_changes"]
