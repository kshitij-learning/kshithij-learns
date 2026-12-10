"""0025: L5 misconceptions, the L5 bake-off and the golden set (B23)."""

from kshitij.db.migrate import run_sql

revision = "0025"
down_revision: str | None = "0024"


def upgrade() -> None:
    run_sql("0025_l5_misconceptions.sql")


def downgrade() -> None:
    run_sql("0025_down.sql")
