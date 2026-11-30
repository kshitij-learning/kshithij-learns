"""0013: content versions, diagnostic cards and fixture flags (B29)."""

from kshitij.db.migrate import run_sql

revision = "0013"
down_revision: str | None = "0012"


def upgrade() -> None:
    run_sql("0013_cards.sql")


def downgrade() -> None:
    run_sql("0013_down.sql")
