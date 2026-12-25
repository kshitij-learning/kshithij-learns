"""The restore check (B50): a faithful copy passes, an older one too, a damaged one does not."""

import json

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict

from kshitij.db import demo_seed, migrate, restored

ROLE = "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES (%s, 'ops', 't')"


def lines(text: str) -> list[dict[str, object]]:
    return [json.loads(line) for line in text.splitlines() if line.startswith("{")]


def test_a_restored_copy_is_checked_against_the_live_database(
    database_url: str, server: str, capsys: pytest.CaptureFixture[str]
) -> None:
    migrate.main(["upgrade", "head"])
    with psycopg.connect(database_url, autocommit=True) as conn:
        demo_seed.seed(conn)
        conn.execute(ROLE, ("before",))
    where = conninfo_to_dict(database_url)
    copy = f"{where['dbname']}_copy"
    with psycopg.connect(f"{server}/postgres", autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE {copy} TEMPLATE "{where["dbname"]}"')
    argv = [str(where["host"]), "--port", str(where["port"]), "--dbname", copy]

    with psycopg.connect(database_url, autocommit=True) as conn:  # written after the backup
        conn.execute(ROLE, ("after",))
    capsys.readouterr()
    assert restored.main(argv) == 0
    out = lines(capsys.readouterr().out)
    roles = next(x for x in out if x.get("table") == "public.user_roles")
    assert (roles["live"], roles["restored"]) == (2, 1)
    assert out[-1] == {"restored_ok": True, "problems": []}

    with psycopg.connect(f"{server}/{copy}", autocommit=True) as conn:
        conn.execute("DROP TABLE alembic_version")
        conn.execute("TRUNCATE user_roles")
    assert restored.main(argv) == 1
    found = str(lines(capsys.readouterr().out)[-1]["problems"])
    assert "schema version" in found
    assert "public.alembic_version is missing" in found
    assert "public.user_roles is empty" in found
