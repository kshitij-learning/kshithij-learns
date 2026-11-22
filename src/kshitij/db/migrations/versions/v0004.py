"""0004: M1 fix and the model-neutral concept_signal check (baseline §11)."""

from kshitij.db.migrate import run_sql

revision = "0004"
down_revision: str | None = "0003"


def upgrade() -> None:
    run_sql("0004_fixes.sql")


def downgrade() -> None:
    run_sql("0004_down.sql")
