"""AWS adapters, tested offline with botocore Stubber (no network, no AWS account, no cost).

These tests check request construction, response parsing, error mapping and the security
rewrite. They do not prove behaviour against real AWS services.
"""

from __future__ import annotations

import io
import json
from datetime import UTC, datetime

import boto3
import pytest
from botocore.response import StreamingBody
from botocore.stub import ANY, Stubber

from app.core.config import Settings
from app.core.errors import PermissionDenied, ProviderError, QueryRejected, ToolTimeout
from app.providers.aws import build_aws_providers
from app.providers.aws.athena_engine import AthenaQueryEngine, scope_query
from app.providers.aws.emr_serverless import EmrServerlessRunner
from app.providers.aws.glue_catalog import GlueCatalog, normalize_type
from app.providers.aws.lakeformation import check_alignment, list_grants, visible_columns
from app.providers.aws.s3_storage import S3ExportStorage
from app.security.policies import Principal

TXN_COLS = [
    "transaction_id", "order_id", "customer_id", "product_id", "quantity", "unit_price", "amount",
    "currency", "payment_method", "card_last4", "status", "transaction_ts", "year", "month",
]  # fmt: skip
CUSTOMER_COLS = ["customer_id", "full_name", "email", "phone", "country", "segment", "signup_date"]
COLUMNS = {"transactions": TXN_COLS, "customers": CUSTOMER_COLS, "orders": ["order_id", "customer_id"]}


def columns_for(table: str) -> list[str]:
    return COLUMNS[table]


class FakeSessions:
    """Hands out real boto3 clients (fake credentials) wrapped in activated Stubbers."""

    def __init__(self) -> None:
        self.clients: dict[str, object] = {}
        self.stubbers: dict[str, Stubber] = {}
        self.roles: list[str | None] = []

    def stub(self, service: str) -> Stubber:
        client = boto3.client(
            service,
            region_name="us-east-1",
            aws_access_key_id="testing",
            aws_secret_access_key="testing",  # noqa: S106
        )
        stubber = Stubber(client)
        stubber.activate()
        self.clients[service], self.stubbers[service] = client, stubber
        return stubber

    def client(self, service: str, role: str | None = None):
        self.roles.append(role)
        return self.clients[service]


def body(data: bytes) -> StreamingBody:
    return StreamingBody(io.BytesIO(data), len(data))


# --------------------------------------------------------------------- scope_query (security rewrite)
def test_viewer_scope_omits_denied_column_even_for_select_star():
    sql = scope_query("SELECT * FROM transactions LIMIT 3", "viewer", columns_for, database="db")
    assert '"card_last4"' not in sql
    assert '"db"."transactions"' in sql


def test_analyst_scope_masks_with_trino_backreferences():
    sql = scope_query("SELECT email FROM customers", "analyst", columns_for, database="db")
    assert "REGEXP_REPLACE(\"email\", '^(.)[^@]*(@.*)$', '$1***$2') AS \"email\"" in sql
    assert "\\1" not in sql


def test_admin_scope_keeps_raw_columns_and_aliases():
    sql = scope_query("SELECT c.email FROM customers AS c", "admin", columns_for, database="db")
    assert '"email"' in sql and "REGEXP_REPLACE" not in sql
    assert 'AS "c"' in sql


def test_scope_rejects_forbidden_tables_and_qualified_names():
    with pytest.raises(PermissionDenied):
        scope_query("SELECT country FROM customers", "viewer", columns_for, database="db")
    with pytest.raises(QueryRejected):
        scope_query("SELECT * FROM other_db.customers", "admin", columns_for, database="db")


def test_scope_leaves_cte_names_alone_and_maps_median():
    sql = scope_query(
        "WITH t AS (SELECT amount FROM transactions) SELECT MEDIAN(amount) AS m FROM t",
        "admin",
        columns_for,
        database="db",
    )
    assert sql.count('"db"."transactions"') == 1
    assert "APPROX_PERCENTILE(amount, 0.5)" in sql


# --------------------------------------------------------------------- Athena engine
def _results(rows: list[list[str | None]]) -> dict:
    header = {"Data": [{"VarCharValue": "status"}, {"VarCharValue": "n"}, {"VarCharValue": "revenue"}]}
    data = [{"Data": [({"VarCharValue": v} if v is not None else {}) for v in r]} for r in rows]
    return {
        "ResultSet": {
            "Rows": [header, *data],
            "ResultSetMetadata": {
                "ColumnInfo": [
                    {"Name": "status", "Type": "varchar"},
                    {"Name": "n", "Type": "bigint"},
                    {"Name": "revenue", "Type": "double"},
                ]
            },
        }
    }


def _engine(sessions: FakeSessions) -> AthenaQueryEngine:
    return AthenaQueryEngine(sessions, columns_for, database="db", workgroup="wg", sleep=lambda _: None)


def test_athena_execute_polls_parses_types_and_reports_scan():
    s = FakeSessions()
    st = s.stub("athena")
    st.add_response(
        "start_query_execution",
        {"QueryExecutionId": "q1"},
        {
            "QueryString": ANY,
            "QueryExecutionContext": {"Database": "db", "Catalog": "AwsDataCatalog"},
            "WorkGroup": "wg",
        },
    )
    st.add_response(
        "get_query_execution", {"QueryExecution": {"QueryExecutionId": "q1", "Status": {"State": "RUNNING"}}}
    )
    st.add_response(
        "get_query_execution",
        {
            "QueryExecution": {
                "QueryExecutionId": "q1",
                "Status": {"State": "SUCCEEDED"},
                "Statistics": {"DataScannedInBytes": 2048, "EngineExecutionTimeInMillis": 120},
            }
        },
    )
    st.add_response(
        "get_query_results", _results([["completed", "9000", "123.5"], ["refunded", "600", None]])
    )
    res = _engine(s).execute(
        "SELECT status, COUNT(*) AS n, SUM(amount) AS revenue FROM transactions GROUP BY 1",
        Principal(user_id="v", role="viewer"),
        timeout=30,
        max_rows=100,
    )
    assert res.columns == ["status", "n", "revenue"]
    assert res.rows == [["completed", 9000, 123.5], ["refunded", 600, None]]
    assert res.bytes_scanned == 2048 and res.engine == "athena" and not res.truncated
    assert s.roles == ["viewer"]
    st.assert_no_pending_responses()


def test_athena_truncates_at_max_rows():
    s = FakeSessions()
    st = s.stub("athena")
    st.add_response("start_query_execution", {"QueryExecutionId": "q2"})
    st.add_response(
        "get_query_execution",
        {"QueryExecution": {"QueryExecutionId": "q2", "Status": {"State": "SUCCEEDED"}}},
    )
    st.add_response("get_query_results", _results([["a", "1", "1"], ["b", "2", "2"], ["c", "3", "3"]]))
    res = _engine(s).execute(
        "SELECT status FROM transactions", Principal(user_id="a", role="admin"), timeout=30, max_rows=2
    )
    assert res.row_count == 2 and res.truncated


def test_athena_user_error_maps_to_query_rejected():
    s = FakeSessions()
    st = s.stub("athena")
    st.add_response("start_query_execution", {"QueryExecutionId": "q3"})
    st.add_response(
        "get_query_execution",
        {
            "QueryExecution": {
                "QueryExecutionId": "q3",
                "Status": {
                    "State": "FAILED",
                    "StateChangeReason": "COLUMN_NOT_FOUND: line 1:8",
                    "AthenaError": {"ErrorCategory": 2, "ErrorType": 1006},
                },
            }
        },
    )
    with pytest.raises(QueryRejected) as e:
        _engine(s).execute(
            "SELECT status FROM transactions", Principal(user_id="a", role="admin"), timeout=30, max_rows=5
        )
    assert "COLUMN_NOT_FOUND" in e.value.details["error"]


def test_athena_timeout_stops_query():
    s = FakeSessions()
    st = s.stub("athena")
    st.add_response("start_query_execution", {"QueryExecutionId": "q4"})
    st.add_response(
        "get_query_execution", {"QueryExecution": {"QueryExecutionId": "q4", "Status": {"State": "RUNNING"}}}
    )
    st.add_response("stop_query_execution", {}, {"QueryExecutionId": "q4"})
    with pytest.raises(ToolTimeout):
        _engine(s).execute(
            "SELECT status FROM transactions", Principal(user_id="a", role="admin"), timeout=0, max_rows=5
        )
    st.assert_no_pending_responses()


def test_athena_access_denied_maps_to_permission_denied():
    s = FakeSessions()
    st = s.stub("athena")
    st.add_client_error(
        "start_query_execution", service_error_code="AccessDeniedException", http_status_code=400
    )
    with pytest.raises(PermissionDenied):
        _engine(s).execute(
            "SELECT status FROM transactions", Principal(user_id="a", role="admin"), timeout=5, max_rows=5
        )


# --------------------------------------------------------------------- Glue catalog
def test_glue_catalog_maps_schema_and_governance_metadata():
    s = FakeSessions()
    glue, s3 = s.stub("glue"), s.stub("s3")
    glue.add_response(
        "get_tables",
        {
            "TableList": [
                {
                    "Name": "transactions",
                    "Parameters": {"recordCount": "10000"},
                    "StorageDescriptor": {
                        "Columns": [
                            {"Name": "amount", "Type": "decimal(12,2)"},
                            {"Name": "card_last4", "Type": "string"},
                        ],
                        "Location": "s3://bucket/curated/transactions/",
                        "InputFormat": "org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat",
                    },
                    "PartitionKeys": [{"Name": "year", "Type": "int"}],
                },
                {"Name": "not_governed", "StorageDescriptor": {"Columns": []}},
            ]
        },
        {"DatabaseName": "db"},
    )
    s3.add_response(
        "list_objects_v2",
        {
            "Contents": [{"Key": "curated/transactions/year=2025/a.parquet", "Size": 100}],
            "IsTruncated": False,
        },
        {"Bucket": "bucket", "Prefix": "curated/transactions/"},
    )
    t = GlueCatalog(s, "db").get_table("transactions")
    assert [c["name"] for c in t["columns"]] == ["amount", "card_last4", "year"]
    assert [c["type"] for c in t["columns"]] == ["DECIMAL(12,2)", "VARCHAR", "INTEGER"]
    assert t["columns"][1]["sensitivity"] == "payment" and t["columns"][2]["partition_key"]
    assert t["row_count"] == 10000 and t["file_count"] == 1 and t["format"] == "parquet"


def test_normalize_type():
    assert normalize_type("bigint") == "BIGINT"
    assert normalize_type("timestamp") == "TIMESTAMP"
    assert normalize_type("varchar(20)") == "VARCHAR"


# --------------------------------------------------------------------- EMR Serverless
def _job_run(state: str) -> dict:
    now = datetime(2026, 12, 1, tzinfo=UTC)
    return {
        "jobRun": {
            "applicationId": "app1",
            "jobRunId": "jr1",
            "arn": JOB_RUN_ARN,
            "createdBy": "arn:aws:iam::111111111111:role/x",
            "createdAt": now,
            "updatedAt": now,
            "executionRole": "arn:aws:iam::111111111111:role/emr",
            "state": state,
            "stateDetails": f"Job run {state.lower()}",
            "releaseLabel": "emr-7.5.0",
            "jobDriver": {"sparkSubmit": {"entryPoint": "s3://bucket/code/main.py"}},
        }
    }


JOB_RUN_ARN = "arn:aws:emr-serverless:us-east-1:111111111111:/applications/app1/jobruns/jr1"


def _runner(s: FakeSessions) -> EmrServerlessRunner:
    return EmrServerlessRunner(
        s,
        bucket="bucket",
        application_id="app1",
        execution_role_arn="arn:aws:iam::111111111111:role/emr",
        sleep=lambda _: None,
    )


def test_emr_runner_submits_registered_job_and_reads_result():
    s = FakeSessions()
    emr, s3 = s.stub("emr-serverless"), s.stub("s3")
    emr.add_response("start_job_run", {"applicationId": "app1", "jobRunId": "jr1", "arn": JOB_RUN_ARN})
    emr.add_response("get_job_run", _job_run("RUNNING"))
    emr.add_response("get_job_run", _job_run("SUCCESS"))
    s3.add_response(
        "get_object", {"Body": body(json.dumps({"job": "data_quality", "status": "succeeded"}).encode())}
    )
    runner = _runner(s)
    result = runner.run("data_quality", ["--dataset", runner.dataset_uri("transactions_v2")], timeout=600)
    assert result["status"] == "succeeded" and result["emr_job_run_id"] == "jr1"
    assert result["report_path"].startswith("s3://bucket/reports/spark/data_quality_")
    assert runner.data_root("raw") == "s3://bucket/raw"
    emr.assert_no_pending_responses()


def test_emr_runner_cancels_on_timeout():
    s = FakeSessions()
    emr = s.stub("emr-serverless")
    emr.add_response("start_job_run", {"applicationId": "app1", "jobRunId": "jr1", "arn": JOB_RUN_ARN})
    emr.add_response("get_job_run", _job_run("RUNNING"))
    emr.add_response(
        "cancel_job_run",
        {"applicationId": "app1", "jobRunId": "jr1"},
        {"applicationId": "app1", "jobRunId": "jr1"},
    )
    with pytest.raises(ToolTimeout):
        _runner(s).run("data_quality", [], timeout=0)
    emr.assert_no_pending_responses()


def test_emr_runner_requires_configuration():
    with pytest.raises(ProviderError):
        EmrServerlessRunner(FakeSessions(), bucket="b", application_id=None, execution_role_arn=None).run(
            "x", [], timeout=1
        )


# --------------------------------------------------------------------- S3 exports
def test_s3_export_storage_encrypts_and_round_trips():
    s = FakeSessions()
    s3 = s.stub("s3")
    s3.add_response(
        "put_object",
        {},
        {
            "Bucket": "bucket",
            "Key": "exports/exp_1.csv",
            "Body": b"a,b\r\n1,2\r\n",
            "ContentType": "text/csv",
            "ServerSideEncryption": "AES256",
        },
    )
    s3.add_response(
        "get_object", {"Body": body(b"a,b\r\n1,2\r\n")}, {"Bucket": "bucket", "Key": "exports/exp_1.csv"}
    )
    storage = S3ExportStorage(s, "bucket")
    loc = storage.write_csv("exp_1", ["a", "b"], [[1, 2]])
    assert loc == "s3://bucket/exports/exp_1.csv"
    assert storage.read_bytes(loc) == b"a,b\r\n1,2\r\n"
    assert storage.download_url(loc) == "/api/exports/exp_1/download"


# --------------------------------------------------------------------- Lake Formation alignment
def test_lake_formation_grants_pagination_and_alignment():
    s = FakeSessions()
    lf = s.stub("lakeformation")
    arn = "arn:aws:iam::111111111111:role/viewer"
    over_grant = {
        "Principal": {"DataLakePrincipalIdentifier": arn},
        "Resource": {"Table": {"DatabaseName": "db", "Name": "customers"}},
        "Permissions": ["SELECT"],
    }
    leaky = {
        "Principal": {"DataLakePrincipalIdentifier": arn},
        "Resource": {
            "TableWithColumns": {"DatabaseName": "db", "Name": "transactions", "ColumnWildcard": {}}
        },
        "Permissions": ["SELECT"],
    }
    lf.add_response("list_permissions", {"PrincipalResourcePermissions": [over_grant], "NextToken": "t"})
    lf.add_response("list_permissions", {"PrincipalResourcePermissions": [leaky]})
    grants = list_grants(s.clients["lakeformation"], arn)
    findings = check_alignment("viewer", visible_columns(grants, "db", COLUMNS))
    critical = {f["resource"] for f in findings if f["severity"] == "critical"}
    assert critical == {"customers", "transactions.card_last4"}


def test_lake_formation_aligned_viewer_has_no_critical_findings():
    grants = [
        {
            "Resource": {
                "TableWithColumns": {
                    "DatabaseName": "db",
                    "Name": "transactions",
                    "ColumnWildcard": {"ExcludedColumnNames": ["card_last4"]},
                }
            },
            "Permissions": ["SELECT"],
        }
    ]
    findings = check_alignment("viewer", visible_columns(grants, "db", COLUMNS))
    assert not [f for f in findings if f["severity"] == "critical"]


# --------------------------------------------------------------------- wiring
def test_build_aws_providers_requires_bucket_and_wires_without_network():
    with pytest.raises(ProviderError):
        build_aws_providers(Settings(execution_mode="aws", aws_s3_bucket=None))
    providers = build_aws_providers(Settings(execution_mode="aws", aws_s3_bucket="bucket"))
    assert providers.mode == "aws" and providers.query.name == "athena"
    assert providers.spark.dataset_uri("orders") == "s3://bucket/curated/orders"
