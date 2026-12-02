"""0016: tutor conversations, messages, steps and checkpoints (B32)."""

from kshitij.db.migrate import run_sql

revision = "0016"
down_revision: str | None = "0015"


def upgrade() -> None:
    run_sql("0016_tutor.sql")


def downgrade() -> None:
    run_sql("0016_down.sql")
