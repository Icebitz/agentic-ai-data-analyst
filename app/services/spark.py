"""Predefined PySpark job registry. Callers choose a job and dataset *names*; paths and
arguments are built server-side, so no arbitrary code or paths reach Spark."""

from __future__ import annotations

from typing import Any

from app.core import store
from app.core.config import get_settings
from app.core.errors import PermissionDenied, ValidationFailed
from app.models.datasets import DATASETS
from app.providers.base import get_providers
from app.security import policies
from app.security.policies import Principal
from app.services.datasets import require_table

SPARK_JOBS = {
    "data_quality": {
        "description": "Null, duplicate and validity profile of one dataset",
        "params": ["dataset"],
    },
    "schema_validation": {
        "description": "Validate a dataset against a schema contract",
        "params": ["dataset", "contract"],
    },
    "compare_datasets": {
        "description": "Full comparison of baseline vs candidate dataset",
        "params": ["base", "candidate"],
    },
    "csv_to_parquet": {
        "description": "Re-curate raw CSV extracts into partitioned Parquet (admin)",
        "params": [],
    },
}


def run_spark_job(principal: Principal, job: str, params: dict[str, str]) -> dict[str, Any]:
    if job not in SPARK_JOBS:
        raise ValidationFailed(f"Unknown Spark job '{job}'", details={"available": sorted(SPARK_JOBS)})
    if job not in policies.policy(principal.role).can_run_spark:
        store.audit(
            action="spark.run",
            decision="deny",
            user_id=principal.user_id,
            role=principal.role,
            resource=job,
            reason="job not permitted for role",
        )
        raise PermissionDenied(f"Role '{principal.role}' may not run Spark job '{job}'")
    missing = [p for p in SPARK_JOBS[job]["params"] if not params.get(p)]
    if missing:
        raise ValidationFailed(f"Missing parameters for '{job}': {missing}")
    for p in ("dataset", "base", "candidate", "contract"):
        if p in params and params[p] not in DATASETS:
            raise ValidationFailed(f"'{params[p]}' is not a known dataset")
    for p in ("dataset", "base", "candidate"):
        if p in params:
            require_table(principal, params[p])

    spark = get_providers().spark
    s = get_settings()
    if job == "data_quality":
        args = [
            "--dataset",
            spark.dataset_uri(params["dataset"]),
            "--key",
            DATASETS[params["dataset"]].primary_key,
        ]
    elif job == "schema_validation":
        args = ["--dataset", spark.dataset_uri(params["dataset"]), "--contract", params["contract"]]
    elif job == "compare_datasets":
        args = [
            "--base",
            spark.dataset_uri(params["base"]),
            "--candidate",
            spark.dataset_uri(params["candidate"]),
            "--key",
            DATASETS[params["base"]].primary_key,
        ]
    else:
        args = ["--input-dir", spark.data_root("raw"), "--output-dir", spark.data_root("curated")]

    result = spark.run(job, args, timeout=s.spark_job_timeout_seconds)
    store.audit(
        action="spark.run",
        decision="allow",
        user_id=principal.user_id,
        role=principal.role,
        resource=job,
        details={"params": params, "report": result.get("report_path")},
    )
    if principal.role != "admin":
        # Spark jobs read raw Parquet; only aggregate outputs leave the job. Drop sample keys of
        # sensitive tables for non-admins as a precaution.
        result.pop("samples", None) if params.get("dataset") == "customers" else None
    return result
