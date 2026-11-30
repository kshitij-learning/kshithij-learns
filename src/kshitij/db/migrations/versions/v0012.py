"""0012: the studio services' database role (B09)."""

from kshitij.db.migrate import run_sql

revision = "0012"
down_revision: str | None = "0011"


def upgrade() -> None:
    run_sql("0012_service_role.sql")


def downgrade() -> None:
    run_sql("0012_down.sql")
