"""Check a database restored from backup against the live one (baseline §14; B50), run as the
`kshitij-db-admin` Cloud Run job during a restore drill (docs/ENVIRONMENTS.md).

    python -m kshitij.db.restored HOST

HOST is the restored instance's private address; the user, password and database name are the
live ones, which a backup carries with it. Both databases are only read. Every table is
counted in full on both sides, so a page that cannot be read fails here. The check fails if the
schema version differs, a table is missing, or a table with rows in the live database is empty.
Fewer rows than live is normal (the backup is older) and is printed, not judged.
"""

import argparse
import json
import os

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo


def read(url: str) -> tuple[str | None, dict[str, int]]:
    """The schema version and every table's row count, in one read-only snapshot."""
    with psycopg.connect(url) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        names = conn.execute(
            "SELECT schemaname, tablename FROM pg_tables "
            "WHERE schemaname NOT IN ('pg_catalog', 'information_schema') ORDER BY 1, 2"
        ).fetchall()
        counts = {}
        for schema, table in names:
            query = sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(schema, table))
            row = conn.execute(query).fetchone()
            counts[f"{schema}.{table}"] = int(row[0]) if row else 0
        version = None
        if "public.alembic_version" in counts:
            found = conn.execute("SELECT version_num FROM alembic_version").fetchone()
            version = str(found[0]) if found else None
    return version, counts


def problems(live_url: str, restored_url: str) -> list[str]:
    live_version, live = read(live_url)
    restored_version, restored = read(restored_url)
    found = []
    if live_version != restored_version:
        found.append(f"schema version: live {live_version}, restored {restored_version}")
    for table, rows in live.items():
        back = restored.get(table)
        print(json.dumps({"table": table, "live": rows, "restored": back}), flush=True)
        if back is None:
            found.append(f"{table} is missing")
        elif rows and not back:
            found.append(f"{table} is empty; live has {rows} rows")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", help="the restored instance's private address")
    parser.add_argument("--port", default=None)
    parser.add_argument("--dbname", default=None)
    args = parser.parse_args(argv)
    live = os.environ["DATABASE_URL"]
    changes = {k: v for k, v in vars(args).items() if v is not None}
    found = problems(live, make_conninfo(live, **changes))
    print(json.dumps({"restored_ok": not found, "problems": found}), flush=True)
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
