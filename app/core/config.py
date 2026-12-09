from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """All runtime configuration. Values come from environment variables / .env."""

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", env_ignore_empty=True
    )

    app_env: Literal["dev", "test", "prod"] = "dev"
    execution_mode: Literal["local", "aws"] = "local"
    llm_mode: Literal["mock", "claude"] = "mock"

    # Claude
    anthropic_api_key: SecretStr | None = None
    claude_model: str = "claude-sonnet-4-5"
    judge_model: str = "claude-sonnet-4-5"
    llm_judge_enabled: bool = True
    price_input_per_mtok: float = 3.0
    price_output_per_mtok: float = 15.0

    # Agent budgets
    max_agent_turns: int = 8
    max_corrections: int = 1
    max_run_seconds: float = 120.0
    max_budget_usd: float = 0.50
    max_context_chars: int = 24_000
    tool_timeout_seconds: float = 30.0
    spark_job_timeout_seconds: float = 300.0
    max_result_rows: int = 500

    # Data
    data_dir: Path = ROOT_DIR / "data"
    reference_date: date = date(2026, 12, 1)
    random_seed: int = 42

    # Security
    auth_secret: SecretStr = SecretStr("change-me-in-production")
    token_ttl_seconds: int = 8 * 3600
    demo_admin_password: SecretStr = SecretStr("admin-demo")
    demo_analyst_password: SecretStr = SecretStr("analyst-demo")
    demo_viewer_password: SecretStr = SecretStr("viewer-demo")
    export_auto_approve_max_rows: int = 1_000
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    # Sandbox
    sandbox_enabled: bool = False
    sandbox_image: str = "agentic-analyst-sandbox:latest"
    sandbox_timeout_seconds: float = 10.0

    # AWS (only used when execution_mode == "aws")
    aws_region: str = "us-east-1"
    aws_s3_bucket: str | None = None
    aws_glue_database: str = "agentic_analyst"
    aws_athena_workgroup: str = "agentic-analyst"
    aws_athena_catalog: str = "AwsDataCatalog"
    aws_athena_output: str | None = None
    aws_emr_application_id: str | None = None
    aws_emr_execution_role_arn: str | None = None
    aws_kms_key_id: str | None = None
    # Optional per-role IAM roles (JSON: {"admin": "arn:...", ...}). When set, Athena queries run under
    # the role's own credentials, so Lake Formation grants act as a second enforcement layer.
    aws_role_arns: dict[str, str] = Field(default_factory=dict)
    aws_catalog_cache_seconds: int = 900

    @model_validator(mode="after")
    def _no_default_secrets_in_prod(self) -> Settings:
        if self.app_env != "prod":
            return self
        defaults = {
            "AUTH_SECRET": (self.auth_secret, "change-me-in-production"),
            "DEMO_ADMIN_PASSWORD": (self.demo_admin_password, "admin-demo"),
            "DEMO_ANALYST_PASSWORD": (self.demo_analyst_password, "analyst-demo"),
            "DEMO_VIEWER_PASSWORD": (self.demo_viewer_password, "viewer-demo"),
        }
        weak = [k for k, (v, d) in defaults.items() if v.get_secret_value() in (d, "")]
        if weak or len(self.auth_secret.get_secret_value()) < 32:
            raise ValueError(
                f"APP_ENV=prod requires strong, non-default values for: {weak or ['AUTH_SECRET']}"
            )
        return self

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def curated_dir(self) -> Path:
        return self.data_dir / "curated"

    @property
    def reports_dir(self) -> Path:
        return self.data_dir / "reports"

    @property
    def exports_dir(self) -> Path:
        return self.data_dir / "exports"

    @property
    def catalog_path(self) -> Path:
        return self.data_dir / "catalog.json"

    @property
    def manifest_path(self) -> Path:
        return self.data_dir / "manifest.json"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "app.db"


@lru_cache
def get_settings() -> Settings:
    return Settings()
