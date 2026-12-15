"""0028: the card_compile and bakeoff_promote decision kinds (v0.48, card provenance)."""

from kshitij.db.migrate import run_sql

revision = "0028"
down_revision: str | None = "0027"


def upgrade() -> None:
    run_sql("0028_card_provenance.sql")


def downgrade() -> None:
    run_sql("0028_down.sql")
