"""0006: cost ledger, effective-dated model prices, prompt registry, result cache (B04a)."""

from kshitij.db.migrate import run_sql

revision = "0006"
down_revision: str | None = "0005"


def upgrade() -> None:
    run_sql("0006_llm_ledger.sql")


def downgrade() -> None:
    run_sql("0006_down.sql")
