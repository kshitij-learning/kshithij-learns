"""0008: embedding stamps, concept vector index, embedding price (B05)."""

from kshitij.db.migrate import run_sql

revision = "0008"
down_revision: str | None = "0007"


def upgrade() -> None:
    run_sql("0008_embeddings.sql")


def downgrade() -> None:
    run_sql("0008_down.sql")
