"""0022: the L1 core factsheet (B20)."""

from kshitij.db.migrate import run_sql

revision = "0022"
down_revision: str | None = "0021"


def upgrade() -> None:
    run_sql("0022_l1_factsheets.sql")


def downgrade() -> None:
    run_sql("0022_down.sql")
