"""0014: practice, answers and the chapter test (B30)."""

from kshitij.db.migrate import run_sql

revision = "0014"
down_revision: str | None = "0013"


def upgrade() -> None:
    run_sql("0014_practice.sql")


def downgrade() -> None:
    run_sql("0014_down.sql")
