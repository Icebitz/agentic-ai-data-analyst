"""Read-only AWS preflight for EXECUTION_MODE=aws.

Makes only Describe/Get/List calls (no resources are created or modified, no queries are run).
Checks identity, bucket access, Glue tables, Athena workgroup cost guardrails, EMR Serverless
capacity limits and Lake Formation alignment with the application policy.

Usage: uv run python scripts/aws_preflight.py   (exit code 1 if any check fails)
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError

from app.core.config import get_settings
from app.models.datasets import DATASETS
from app.providers.aws.lakeformation import check_alignment, list_grants, visible_columns
from app.providers.aws.session import AwsSessions


def check(
    name: str, fn: Callable[[], dict[str, Any]], results: list[dict[str, Any]]
) -> dict[str, Any] | None:
    try:
        detail = fn()
        ok = detail.pop("_ok", True)
        results.append({"check": name, "ok": ok, **detail})
        return detail
    except (ClientError, BotoCoreError, NoCredentialsError, ValueError) as e:
        results.append({"check": name, "ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}"})
        return None


def main() -> int:
    s = get_settings()
    if not s.aws_s3_bucket:
        print("AWS_S3_BUCKET is not set; nothing to check.", file=sys.stderr)
        return 1
    aws = AwsSessions(s.aws_region, s.aws_role_arns)
    results: list[dict[str, Any]] = []

    check("identity", lambda: {"arn": aws.client("sts").get_caller_identity()["Arn"]}, results)

    def bucket() -> dict[str, Any]:
        aws.client("s3").head_bucket(Bucket=s.aws_s3_bucket)
        return {"bucket": s.aws_s3_bucket}

    check("s3_bucket", bucket, results)

    def glue() -> dict[str, Any]:
        tables: list[dict[str, Any]] = []
        for page in aws.client("glue").get_paginator("get_tables").paginate(DatabaseName=s.aws_glue_database):
            tables.extend(page["TableList"])
        names = {t["Name"] for t in tables}
        missing = sorted(set(DATASETS) - names)
        return {"database": s.aws_glue_database, "missing_tables": missing, "_ok": not missing}

    check("glue_tables", glue, results)

    def athena() -> dict[str, Any]:
        cfg = aws.client("athena").get_work_group(WorkGroup=s.aws_athena_workgroup)["WorkGroup"][
            "Configuration"
        ]
        cutoff = cfg.get("BytesScannedCutoffPerQuery")
        enforced = cfg.get("EnforceWorkGroupConfiguration", False)
        return {"bytes_scanned_cutoff": cutoff, "enforced": enforced, "_ok": bool(cutoff) and enforced}

    check("athena_workgroup_guardrails", athena, results)

    if s.aws_emr_application_id:

        def emr() -> dict[str, Any]:
            app = aws.client("emr-serverless").get_application(applicationId=s.aws_emr_application_id)[
                "application"
            ]
            return {
                "state": app["state"],
                "maximum_capacity": app.get("maximumCapacity"),
                "auto_stop": app.get("autoStopConfiguration"),
                "_ok": bool(app.get("maximumCapacity"))
                and app.get("autoStopConfiguration", {}).get("enabled", False),
            }

        check("emr_serverless_limits", emr, results)

    if s.aws_role_arns:
        glue_cols: dict[str, list[str]] = {}
        for page in aws.client("glue").get_paginator("get_tables").paginate(DatabaseName=s.aws_glue_database):
            for t in page["TableList"]:
                sd = t.get("StorageDescriptor", {})
                glue_cols[t["Name"]] = [
                    c["Name"] for c in [*sd.get("Columns", []), *t.get("PartitionKeys", [])]
                ]
        for role, arn in s.aws_role_arns.items():

            def lf(role: str = role, arn: str = arn) -> dict[str, Any]:
                grants = list_grants(aws.client("lakeformation"), arn)
                findings = check_alignment(role, visible_columns(grants, s.aws_glue_database, glue_cols))
                return {
                    "role": role,
                    "findings": findings,
                    "_ok": not any(f["severity"] == "critical" for f in findings),
                }

            check(f"lake_formation_{role}", lf, results)
    else:
        results.append(
            {
                "check": "lake_formation",
                "ok": True,
                "note": "AWS_ROLE_ARNS not set; app-layer enforcement only",
            }
        )

    print(json.dumps({"region": s.aws_region, "results": results}, indent=2, default=str))
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
