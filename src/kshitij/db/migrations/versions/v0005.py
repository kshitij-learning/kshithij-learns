"""0005: sign-in identity, roles, consents and student row-level security (B02)."""

from kshitij.db.migrate import run_sql

revision = "0005"
down_revision: str | None = "0004"


def upgrade() -> None:
    run_sql("0005_identity_and_rls.sql")


def downgrade() -> None:
    run_sql("0005_down.sql")
