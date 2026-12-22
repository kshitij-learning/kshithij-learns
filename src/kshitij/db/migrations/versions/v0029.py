"""0029: which release of each chapter is live (B48)."""

from kshitij.db.migrate import run_sql

revision = "0029"
down_revision: str | None = "0028"


def upgrade() -> None:
    run_sql("0029_live_versions.sql")


def downgrade() -> None:
    run_sql("0029_down.sql")
