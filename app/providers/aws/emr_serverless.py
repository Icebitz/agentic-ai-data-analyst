"""EMR Serverless runner for the predefined PySpark jobs.

Only jobs from the fixed registry run; the entry point and job code are uploaded once to
s3://<bucket>/<code_prefix>/ (`make aws-upload-spark`). Results are written by the job to S3 as
JSON and read back here. Runs are bounded by executionTimeoutMinutes on the AWS side and by a
client-side deadline that cancels the job run.
"""

from __future__ import annotations

import contextlib
import json
import math
import time
from collections.abc import Callable
from typing import Any, Literal

from botocore.exceptions import BotoCoreError, ClientError

from app.core.errors import ProviderError, ToolTimeout
from app.core.logging import new_id

_TERMINAL = {"SUCCESS", "FAILED", "CANCELLED"}


class EmrServerlessRunner:
    def __init__(
        self,
        sessions: Any,
        *,
        bucket: str,
        application_id: str | None,
        execution_role_arn: str | None,
        code_prefix: str = "code",
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.sessions = sessions
        self.bucket = bucket
        self.application_id = application_id
        self.execution_role_arn = execution_role_arn
        self.code_prefix = code_prefix
        self._sleep = sleep

    def dataset_uri(self, table: str) -> str:
        return f"s3://{self.bucket}/curated/{table}"

    def data_root(self, zone: Literal["raw", "curated"]) -> str:
        return f"s3://{self.bucket}/{zone}"

    def run(self, job: str, args: list[str], *, timeout: float) -> dict[str, Any]:
        if not (self.application_id and self.execution_role_arn):
            raise ProviderError(
                "EMR Serverless is not configured (AWS_EMR_APPLICATION_ID / AWS_EMR_EXECUTION_ROLE_ARN)"
            )
        emr = self.sessions.client("emr-serverless")
        job_id = new_id("job")
        output_key = f"reports/spark/{job}_{job_id}.json"
        code = f"s3://{self.bucket}/{self.code_prefix}"
        try:
            run_id = emr.start_job_run(
                applicationId=self.application_id,
                executionRoleArn=self.execution_role_arn,
                name=f"{job}-{job_id}",
                executionTimeoutMinutes=max(5, math.ceil(timeout / 60)),
                jobDriver={
                    "sparkSubmit": {
                        "entryPoint": f"{code}/main.py",
                        "entryPointArguments": [job, *args, "--output", f"s3://{self.bucket}/{output_key}"],
                        "sparkSubmitParameters": (
                            f"--py-files {code}/spark_jobs.zip "
                            "--conf spark.executor.cores=2 --conf spark.executor.memory=4g "
                            "--conf spark.dynamicAllocation.maxExecutors=4"
                        ),
                    }
                },
                configurationOverrides={
                    "monitoringConfiguration": {
                        "s3MonitoringConfiguration": {"logUri": f"s3://{self.bucket}/logs/emr/"}
                    }
                },
                tags={"app": "agentic-analyst", "job": job},
            )["jobRunId"]
            state, details = self._wait(emr, run_id, time.monotonic() + timeout, timeout)
            if state != "SUCCESS":
                raise ProviderError(
                    f"Spark job '{job}' {state.lower()}",
                    details={"job_run_id": run_id, "error": details[:500]},
                )
            body = self.sessions.client("s3").get_object(Bucket=self.bucket, Key=output_key)["Body"].read()
        except (ClientError, BotoCoreError) as e:
            raise ProviderError(
                f"EMR Serverless request failed for '{job}'", details={"error": str(e)[:300]}
            ) from e
        result = json.loads(body)
        result["report_path"] = f"s3://{self.bucket}/{output_key}"
        result["emr_job_run_id"] = run_id
        return result

    def _wait(self, emr: Any, run_id: str, deadline: float, timeout: float) -> tuple[str, str]:
        delay = 2.0
        while True:
            job_run = emr.get_job_run(applicationId=self.application_id, jobRunId=run_id)["jobRun"]
            if job_run["state"] in _TERMINAL:
                return job_run["state"], job_run.get("stateDetails", "")
            if time.monotonic() + delay > deadline:
                with contextlib.suppress(ClientError, BotoCoreError):
                    emr.cancel_job_run(applicationId=self.application_id, jobRunId=run_id)
                raise ToolTimeout(
                    f"Spark job exceeded {timeout:.0f}s and was cancelled", details={"job_run_id": run_id}
                )
            self._sleep(delay)
            delay = min(delay * 1.5, 15.0)
