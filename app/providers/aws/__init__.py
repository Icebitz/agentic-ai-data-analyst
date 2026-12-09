"""AWS providers: Glue catalog, Athena, EMR Serverless and S3, selected by EXECUTION_MODE=aws.

These adapters use documented boto3 APIs and are unit-tested with botocore Stubber. They have
not been verified against a live AWS account in this repository; see docs/design.md.
"""

from __future__ import annotations

from app.core.config import Settings
from app.core.errors import ProviderError
from app.providers.aws.athena_engine import AthenaQueryEngine
from app.providers.aws.emr_serverless import EmrServerlessRunner
from app.providers.aws.glue_catalog import GlueCatalog
from app.providers.aws.s3_storage import S3ExportStorage
from app.providers.aws.session import AwsSessions
from app.providers.base import Providers
from app.security.policies import Principal

_SYSTEM = Principal(user_id="system:catalog", role="admin")


def build_aws_providers(settings: Settings) -> Providers:
    if not settings.aws_s3_bucket:
        raise ProviderError("EXECUTION_MODE=aws requires AWS_S3_BUCKET")
    sessions = AwsSessions(settings.aws_region, settings.aws_role_arns)
    catalog = GlueCatalog(
        sessions, settings.aws_glue_database, cache_seconds=settings.aws_catalog_cache_seconds
    )
    engine = AthenaQueryEngine(
        sessions,
        lambda table: [c["name"] for c in catalog.get_table(table)["columns"]],
        database=settings.aws_glue_database,
        workgroup=settings.aws_athena_workgroup,
        catalog=settings.aws_athena_catalog,
        output_location=settings.aws_athena_output,
    )
    # COUNT(*) on Parquet is answered from file metadata; results are cached with the catalog.
    catalog.count_rows = lambda table: int(
        engine.execute(
            f'SELECT COUNT(*) FROM "{table}"', _SYSTEM, timeout=settings.tool_timeout_seconds, max_rows=1
        ).rows[0][0]
    )
    return Providers(
        mode="aws",
        catalog=catalog,
        query=engine,
        spark=EmrServerlessRunner(
            sessions,
            bucket=settings.aws_s3_bucket,
            application_id=settings.aws_emr_application_id,
            execution_role_arn=settings.aws_emr_execution_role_arn,
        ),
        storage=S3ExportStorage(sessions, settings.aws_s3_bucket, kms_key_id=settings.aws_kms_key_id),
    )
