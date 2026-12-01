"""0015: gap profile, probe answers and evidence (B31)."""

from kshitij.db.migrate import run_sql

revision = "0015"
down_revision: str | None = "0014"


def upgrade() -> None:
    run_sql("0015_gaps.sql")


def downgrade() -> None:
    run_sql("0015_down.sql")
