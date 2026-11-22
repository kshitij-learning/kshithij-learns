"""0002: v5 gap fixes, imported unchanged from the design pack (code/02)."""

from kshitij.db.migrate import run_sql

revision = "0002"
down_revision: str | None = "0001"


def upgrade() -> None:
    run_sql("0002_schema_v5_gaps.sql")


def downgrade() -> None:
    run_sql("0002_down.sql")
