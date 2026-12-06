"""0021: answer keys, dedupe and concept mapping (B13-B15)."""

from kshitij.db.migrate import run_sql

revision = "0021"
down_revision: str | None = "0020"


def upgrade() -> None:
    run_sql("0021_intake_keys_mapping.sql")


def downgrade() -> None:
    run_sql("0021_down.sql")
