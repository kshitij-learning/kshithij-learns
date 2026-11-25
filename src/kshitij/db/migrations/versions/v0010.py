"""0010: manifest, layer status, pipeline runs and steps, idempotency store, worker role (B07)."""

from kshitij.db.migrate import run_sql

revision = "0010"
down_revision: str | None = "0009"


def upgrade() -> None:
    run_sql("0010_orchestrator.sql")


def downgrade() -> None:
    run_sql("0010_down.sql")
