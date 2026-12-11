"""0027: L6+7, L8 with key checks, option matching and card releases (B24 + B25)."""

from kshitij.db.migrate import run_sql

revision = "0027"
down_revision: str | None = "0026"


def upgrade() -> None:
    run_sql("0027_l678_cards.sql")


def downgrade() -> None:
    run_sql("0027_down.sql")
