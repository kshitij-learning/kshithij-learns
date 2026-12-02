"""0017: demo students and demo-only resets (B45)."""

from kshitij.db.migrate import run_sql

revision = "0017"
down_revision: str | None = "0016"


def upgrade() -> None:
    run_sql("0017_demo.sql")


def downgrade() -> None:
    run_sql("0017_down.sql")
