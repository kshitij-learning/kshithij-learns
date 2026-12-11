"""0026: a bake-off run can be voided (B23 follow-up)."""

from kshitij.db.migrate import run_sql

revision = "0026"
down_revision: str | None = "0025"


def upgrade() -> None:
    run_sql("0026_l5_bakeoff_void.sql")


def downgrade() -> None:
    run_sql("0026_down.sql")
