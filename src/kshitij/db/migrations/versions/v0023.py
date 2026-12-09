"""0023: L2 exam overlay, L3 objectives, L4 prerequisite strength (B21)."""

from kshitij.db.migrate import run_sql

revision = "0023"
down_revision: str | None = "0022"


def upgrade() -> None:
    run_sql("0023_l2_l3_l4.sql")


def downgrade() -> None:
    run_sql("0023_down.sql")
