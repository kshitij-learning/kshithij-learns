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
# Google-signed OIDC tokens of service accounts (Cloud Tasks, the smoke test): B09.
GOOGLE_OIDC_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"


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
    # B09: service accounts whose Google-signed ID tokens this service accepts, and the
    # audience those tokens must name (this service's URL). Roles still come from user_roles,
    # keyed by the account's email.
    service_accounts: list[str] = Field(default_factory=list)
    service_audience: str | None = Field(default=None, pattern=r"^https://")
    # B29, B48: a published content version served for its chapter until an admin changes what
    # is live there (content.live); a fixture is served only this way. /readyz refuses one that
    # does not exist or is not published, and in prod one marked fixture (baseline §8).
    content_version: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9._-]{2,80}$")
    # B32: the tutor. Off unless this service is the chat bulkhead (kshitij-chat); the kill
    # switch is the same flag. Model Armor screens every tutor input and output and fails
    # closed; None (local dev and tests) skips the screen.
    tutor_enabled: bool = False
    tutor_daily_messages: int = Field(default=30, ge=1)  # D10
    model_armor_template: str | None = Field(
        default=None, pattern=r"^projects/[^/]+/locations/[a-z0-9-]+/templates/[A-Za-z0-9_-]+$"
    )
    # B11: where uploaded papers are kept. A private Cloud Storage bucket in shared
    # environments; locally a folder (default: a `kshitij-papers` folder in the temp dir).
    papers_bucket: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9._-]{1,220}$")
    papers_dir: Path | None = None
    # B52: requests one signed-in person may make, per instance: a steady rate with room for a
    # burst. Far above what the app sends; it stops a script, not a student.
    requests_per_second: float = Field(default=20, gt=0)
    requests_burst: int = Field(default=60, ge=1)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    trace_exporter: Literal["none", "console", "cloud_trace"] = "none"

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
        if self.papers_bucket is None:
            raise ValueError(f"{self.environment} must keep papers in KSHITIJ_PAPERS_BUCKET")
        return self

    @model_validator(mode="after")
    def _service_accounts_need_an_audience(self) -> "Settings":
        if self.service_accounts and not self.service_audience:
            raise ValueError("KSHITIJ_SERVICE_ACCOUNTS needs KSHITIJ_SERVICE_AUDIENCE")
        if any("@" not in account for account in self.service_accounts):
            raise ValueError("KSHITIJ_SERVICE_ACCOUNTS holds service account emails")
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
