"""0019: the concept graph (B10)."""

from kshitij.db.migrate import run_sql

revision = "0019"
down_revision: str | None = "0018"


def upgrade() -> None:
    run_sql("0019_graph.sql")


def downgrade() -> None:
    run_sql("0019_down.sql")
