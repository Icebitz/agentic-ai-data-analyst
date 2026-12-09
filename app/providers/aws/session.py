"""boto3 session/client factory with optional per-role STS credentials.

Without `AWS_ROLE_ARNS` every call uses the default credential chain (env, profile, task role).
With it, data-plane calls for a principal run under that role's IAM identity, so AWS-side
controls (Lake Formation grants, IAM, workgroup policies) also apply per role.
"""

from __future__ import annotations

import threading
import time
from typing import Any

import boto3
from botocore.config import Config

_CLIENT_CONFIG = Config(retries={"max_attempts": 3, "mode": "standard"}, connect_timeout=5, read_timeout=30)
_REFRESH_MARGIN_S = 120


class AwsSessions:
    def __init__(self, region: str, role_arns: dict[str, str] | None = None):
        self.region = region
        self.role_arns = dict(role_arns or {})
        self._base = boto3.Session(region_name=region)
        self._sessions: dict[str, tuple[boto3.Session, float]] = {}
        self._clients: dict[tuple[str, str], tuple[Any, float]] = {}
        self._lock = threading.Lock()

    def _session(self, role: str | None) -> tuple[boto3.Session, float]:
        arn = self.role_arns.get(role or "")
        if not arn:
            return self._base, float("inf")
        cached = self._sessions.get(arn)
        if cached and cached[1] - _REFRESH_MARGIN_S > time.time():
            return cached
        creds = self._base.client("sts", config=_CLIENT_CONFIG).assume_role(
            RoleArn=arn, RoleSessionName=f"agentic-analyst-{role}", DurationSeconds=900
        )["Credentials"]
        session = boto3.Session(
            aws_access_key_id=creds["AccessKeyId"],
            aws_secret_access_key=creds["SecretAccessKey"],
            aws_session_token=creds["SessionToken"],
            region_name=self.region,
        )
        entry = (session, creds["Expiration"].timestamp())
        self._sessions[arn] = entry
        return entry

    def client(self, service: str, role: str | None = None) -> Any:
        """Cached client for `service`, using the role's credentials if a role ARN is configured."""
        key = (service, role if role in self.role_arns else "")
        with self._lock:
            cached = self._clients.get(key)
            if cached and cached[1] - _REFRESH_MARGIN_S > time.time():
                return cached[0]
            session, expires = self._session(role)
            client = session.client(service, config=_CLIENT_CONFIG)
            self._clients[key] = (client, expires)
            return client


def split_s3_uri(uri: str) -> tuple[str, str]:
    if not uri.startswith("s3://"):
        raise ValueError(f"not an S3 URI: {uri}")
    bucket, _, key = uri[5:].partition("/")
    return bucket, key
