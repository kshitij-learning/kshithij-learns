"""0018: paper intake and layout (B11)."""

from kshitij.db.migrate import run_sql

revision = "0018"
down_revision: str | None = "0017"


def upgrade() -> None:
    run_sql("0018_papers.sql")


def downgrade() -> None:
    run_sql("0018_down.sql")
