"""0011: review items and the review audit trail (B08)."""

from kshitij.db.migrate import run_sql

revision = "0011"
down_revision: str | None = "0010"


def upgrade() -> None:
    run_sql("0011_review.sql")


def downgrade() -> None:
    run_sql("0011_down.sql")
