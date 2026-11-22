"""0003: extraction extension, imported unchanged from the design pack (code/03)."""

from kshitij.db.migrate import run_sql

revision = "0003"
down_revision: str | None = "0002"


def upgrade() -> None:
    run_sql("0003_schema_extraction_ext.sql")


def downgrade() -> None:
    run_sql("0003_down.sql")
