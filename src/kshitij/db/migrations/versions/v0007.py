"""0007: Batch API jobs and items, explicit context caches, batch and cache prices (B04b)."""

from kshitij.db.migrate import run_sql

revision = "0007"
down_revision: str | None = "0006"


def upgrade() -> None:
    run_sql("0007_llm_batch_cache.sql")


def downgrade() -> None:
    run_sql("0007_down.sql")
