"""Service configuration, read from environment variables (baseline §14: none in code)."""

import os
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Identity Platform (Firebase Auth) ID tokens are signed by this Google service account.
GOOGLE_JWKS_URL = (
    "https://www.googleapis.com/service_accounts/v1/jwk/securetoken@system.gserviceaccount.com"
)
GOOGLE_ISSUER_PREFIX = "https://securetoken.google.com/"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="KSHITIJ_", extra="forbid", frozen=True, populate_by_name=True
    )

    environment: Literal["dev", "staging", "prod"] = "dev"
    service_name: str = "kshitij-api"
    gcp_project: str
    # Shared with the migration runner, hence no KSHITIJ_ prefix.
    database_url: str = Field(validation_alias="DATABASE_URL", pattern=r"^postgres(ql)?://")
    db_pool_max_size: int = Field(default=10, ge=1)
    db_statement_timeout_ms: int = Field(default=2000, ge=1)
    auth_jwks_url: str = Field(default=GOOGLE_JWKS_URL, pattern=r"^https?://")
    # Dev only: verify against a local key set (tools/dev_token) instead of fetching one.
    auth_jwks_file: Path | None = None
    auth_issuer: str | None = None
    auth_audience: str | None = None
    # LLM gateway (B04a). The fake provider keeps local runs and tests off the network.
    llm_provider: Literal["vertex", "fake"] = "fake"
    # Only `global` serves every routed model (measured 22 Nov 2026, baseline v0.8).
    vertex_location: str = "global"
    vertex_fallback_location: str | None = None
    # B04b: where Batch API jobs read requests and write results; None disables batch.
    llm_batch_bucket: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9._-]{1,220}$")
    llm_daily_cap_usd: Decimal = Field(default=Decimal(25), gt=0)  # D10: $25 build, $20 chat
    # B07: where pipeline steps are queued. `local` runs them in this process; Cloud Tasks
    # posts them to the worker endpoint (verified live at B09).
    queue_provider: Literal["local", "cloud_tasks"] = "local"
    tasks_location: str = "asia-south1"
    worker_url: str | None = Field(default=None, pattern=r"^https://")
    tasks_service_account: str | None = None
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    trace_exporter: Literal["none", "console"] = "none"

    @property
    def issuer(self) -> str:
        return self.auth_issuer or GOOGLE_ISSUER_PREFIX + self.gcp_project

    @property
    def audience(self) -> str:
        return self.auth_audience or self.gcp_project

    @model_validator(mode="after")
    def _no_unknown_variables(self) -> "Settings":
        """A misspelt KSHITIJ_* variable would otherwise be ignored and its default used."""
        prefix = "KSHITIJ_"
        known = {prefix + name.upper() for name in type(self).model_fields}
        unknown = sorted(k for k in os.environ if k.startswith(prefix) and k not in known)
        if unknown:
            raise ValueError(f"unknown settings in the environment: {', '.join(unknown)}")
        return self

    @model_validator(mode="after")
    def _shared_environments_trust_only_google(self) -> "Settings":
        """Staging and prod accept Identity Platform tokens for their own project, nothing else."""
        if self.environment == "dev":
            return self
        if (
            self.auth_jwks_url != GOOGLE_JWKS_URL
            or self.auth_jwks_file is not None
            or self.issuer != GOOGLE_ISSUER_PREFIX + self.gcp_project
            or self.audience != self.gcp_project
        ):
            raise ValueError(f"{self.environment} must verify Identity Platform tokens only")
        if self.llm_provider != "vertex":
            raise ValueError(f"{self.environment} must call the real model provider")
        if self.queue_provider != "cloud_tasks":
            raise ValueError(f"{self.environment} must queue steps on Cloud Tasks")
        return self

    @model_validator(mode="after")
    def _cloud_tasks_needs_a_worker(self) -> "Settings":
        if self.queue_provider == "cloud_tasks" and not (
            self.worker_url and self.tasks_service_account
        ):
            raise ValueError(
                "Cloud Tasks needs KSHITIJ_WORKER_URL and KSHITIJ_TASKS_SERVICE_ACCOUNT"
            )
        return self
