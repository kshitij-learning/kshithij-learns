"""0009: decision log, cost estimates (B06)."""

from kshitij.db.migrate import run_sql

revision = "0009"
down_revision: str | None = "0008"


def upgrade() -> None:
    run_sql("0009_decisions_and_estimates.sql")


def downgrade() -> None:
    run_sql("0009_down.sql")
