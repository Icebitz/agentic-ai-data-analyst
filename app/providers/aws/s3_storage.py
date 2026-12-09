"""S3 storage for approved exports. Objects are encrypted at rest (SSE-KMS if a key is configured,
otherwise SSE-S3) and are only served through the authenticated, audited download endpoint."""

from __future__ import annotations

import csv
import io
from pathlib import PurePosixPath
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError

from app.core.errors import ProviderError
from app.providers.aws.session import split_s3_uri


class S3ExportStorage:
    def __init__(self, sessions: Any, bucket: str, *, kms_key_id: str | None = None, prefix: str = "exports"):
        self.sessions = sessions
        self.bucket = bucket
        self.kms_key_id = kms_key_id
        self.prefix = prefix

    def write_csv(self, export_id: str, columns: list[str], rows: list[list[Any]]) -> str:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(columns)
        writer.writerows(rows)
        key = f"{self.prefix}/{export_id}.csv"
        encryption = (
            {"ServerSideEncryption": "aws:kms", "SSEKMSKeyId": self.kms_key_id}
            if self.kms_key_id
            else {"ServerSideEncryption": "AES256"}
        )
        try:
            self.sessions.client("s3").put_object(
                Bucket=self.bucket,
                Key=key,
                Body=buf.getvalue().encode(),
                ContentType="text/csv",
                **encryption,
            )
        except (ClientError, BotoCoreError) as e:
            raise ProviderError("Could not write export to S3", details={"error": str(e)[:300]}) from e
        return f"s3://{self.bucket}/{key}"

    def read_bytes(self, location: str) -> bytes:
        bucket, key = split_s3_uri(location)
        try:
            return self.sessions.client("s3").get_object(Bucket=bucket, Key=key)["Body"].read()
        except (ClientError, BotoCoreError) as e:
            raise ProviderError("Could not read export from S3", details={"error": str(e)[:300]}) from e

    def download_url(self, location: str) -> str:
        return f"/api/exports/{PurePosixPath(location).stem}/download"
