"""Migration runner (baseline §14), reading DATABASE_URL.

    python -m kshitij.db.migrate upgrade [head]
    python -m kshitij.db.migrate downgrade <revision|base>
    python -m kshitij.db.migrate current

Migrations run as a command or job, never over HTTP. In Cloud Run this is a job that runs
before a new service revision goes live (B09).
"""

import argparse
import os
from pathlib import Path

from alembic import command, op
from alembic.config import Config
from alembic.script import ScriptDirectory

HERE = Path(__file__).parent
POSTGRES_SCHEMES = ("postgresql", "postgres", "postgresql+psycopg")


def sqlalchemy_url(url: str) -> str:
    """Alembic needs a SQLAlchemy URL; the application itself uses psycopg directly (§5)."""
    scheme, sep, rest = url.partition("://")
    if not sep or scheme not in POSTGRES_SCHEMES:
        raise ValueError("DATABASE_URL must be a postgresql:// URL")
    return f"postgresql+psycopg://{rest}"


def alembic_config(url: str | None = None) -> Config:
    config = Config()
    config.set_main_option("script_location", str(HERE / "migrations"))
    if url is not None:
        # Config values are %-interpolated; a percent-encoded password must survive that.
        config.set_main_option("sqlalchemy.url", sqlalchemy_url(url).replace("%", "%%"))
    return config


def schema_head() -> str:
    """The revision a fully migrated database reports; /readyz compares against it."""
    head = ScriptDirectory.from_config(alembic_config()).get_current_head()
    if head is None:
        raise RuntimeError("no migration revisions found")
    return head


def run_sql(name: str) -> None:
    """Run one SQL file from db/sql inside the current migration's transaction.

    The file goes to psycopg with no parameters at all, so a '%' in it is a character, not a
    placeholder (SQLAlchemy's exec_driver_sql passes an empty tuple, which psycopg parses).
    """
    driver = op.get_bind().connection.driver_connection
    if driver is None:
        raise RuntimeError("migration has no database connection")
    driver.execute((HERE / "sql" / name).read_text())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Kshitij database migrations")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("upgrade").add_argument("target", nargs="?", default="head")
    commands.add_parser("downgrade").add_argument("target")
    commands.add_parser("current")
    args = parser.parse_args(argv)

    url = os.environ.get("DATABASE_URL")
    if not url:
        parser.error("DATABASE_URL is not set")
    config = alembic_config(url)
    if args.command == "upgrade":
        command.upgrade(config, args.target)
    elif args.command == "downgrade":
        command.downgrade(config, args.target)
    else:
        command.current(config)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
