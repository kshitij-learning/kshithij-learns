"""0020: transcription (B12)."""

from kshitij.db.migrate import run_sql

revision = "0020"
down_revision: str | None = "0019"


def upgrade() -> None:
    run_sql("0020_transcription.sql")


def downgrade() -> None:
    run_sql("0020_down.sql")
