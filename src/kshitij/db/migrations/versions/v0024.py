"""0024: L9 core question templates and the vocabulary lock (B22)."""

from kshitij.db.migrate import run_sql

revision = "0024"
down_revision: str | None = "0023"


def upgrade() -> None:
    run_sql("0024_l9_vocabulary.sql")


def downgrade() -> None:
    run_sql("0024_down.sql")
