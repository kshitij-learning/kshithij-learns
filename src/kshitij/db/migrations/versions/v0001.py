"""0001: v5 core schema, imported unchanged from the design pack (code/01)."""

from kshitij.db.migrate import run_sql

revision = "0001"
down_revision: str | None = None


def upgrade() -> None:
    run_sql("0001_schema_v5_ordered.sql")


def downgrade() -> None:
    run_sql("0001_down.sql")
