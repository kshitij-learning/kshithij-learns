"""The kernel against a real Postgres: row-level security, M5 isolation across pooled
connections, the role store and readiness."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from kshitij.db import migrate
from kshitij.kernel.auth import PostgresPrincipalStore, Principal
from kshitij.kernel.db import student_transaction
from kshitij.main import create_app
from tests.kernel.conftest import make_settings

STUDENT_A = uuid.UUID("aaaaaaaa-0000-4000-8000-000000000001")
STUDENT_B = uuid.UUID("bbbbbbbb-0000-4000-8000-000000000002")
RUNTIME_USER = "kshitij_runtime_test"
RUNTIME_PASSWORD = "runtime-test-only"  # noqa: S105 - throwaway role in a test container

Pool = AsyncConnectionPool[AsyncConnection[tuple[object, ...]]]


def as_user(url: str, user: str, password: str) -> str:
    parts = urlsplit(url)
    host = parts.netloc.rsplit("@", 1)[1]
    return urlunsplit(parts._replace(netloc=f"{user}:{password}@{host}"))


@pytest.fixture
def seeded(database_url: str) -> str:
    """A migrated database with two students, an answer each, and a runtime login role that
    is a member of student_api_role (as B09's per-service users will be)."""
    migrate.main(["upgrade", "head"])
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute(
            f"""DO $$ BEGIN
                  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{RUNTIME_USER}') THEN
                    CREATE ROLE {RUNTIME_USER} LOGIN PASSWORD '{RUNTIME_PASSWORD}'
                      IN ROLE student_api_role;
                  END IF;
                END $$"""
        )
        conn.execute(
            "INSERT INTO students (student_id, name, auth_uid) VALUES "
            "(%s, 'Asha', 'uid-a'), (%s, 'Bala', 'uid-b')",
            (STUDENT_A, STUDENT_B),
        )
        conn.execute(
            "INSERT INTO student_answers (student_id, is_correct) VALUES (%s, true), (%s, false)",
            (STUDENT_A, STUDENT_B),
        )
    return as_user(database_url, RUNTIME_USER, RUNTIME_PASSWORD)


@pytest.fixture
async def pool(seeded: str) -> AsyncIterator[Pool]:
    async with AsyncConnectionPool(seeded, min_size=1, max_size=1, open=False) as runtime_pool:
        yield runtime_pool


async def answers(conn: AsyncConnection[tuple[object, ...]]) -> list[object]:
    cursor = await conn.execute("SELECT student_id FROM student_answers ORDER BY student_id")
    return [row[0] for row in await cursor.fetchall()]


async def test_each_student_sees_only_their_own_answers(pool: Pool) -> None:
    async with student_transaction(pool, STUDENT_A) as conn:
        assert await answers(conn) == [STUDENT_A]
    async with student_transaction(pool, STUDENT_B) as conn:
        assert await answers(conn) == [STUDENT_B]


async def test_m5_the_setting_does_not_survive_on_the_pooled_connection(pool: Pool) -> None:
    async with student_transaction(pool, STUDENT_A) as conn:
        assert await answers(conn) == [STUDENT_A]

    # The pool has one connection, so this is the same one: it must fail, not show A's rows.
    with pytest.raises(psycopg.errors.InvalidTextRepresentation):
        async with pool.connection() as conn:
            await answers(conn)


async def test_a_fresh_connection_without_a_student_fails_closed(pool: Pool) -> None:
    with pytest.raises(psycopg.errors.UndefinedObject):
        async with pool.connection() as conn:
            await answers(conn)


async def test_a_student_cannot_write_another_students_answer(pool: Pool) -> None:
    with pytest.raises(psycopg.errors.InsufficientPrivilege, match="row-level security"):
        async with student_transaction(pool, STUDENT_A) as conn:
            await conn.execute(
                "INSERT INTO student_answers (student_id, is_correct) VALUES (%s, true)",
                (STUDENT_B,),
            )


async def test_a_student_can_write_their_own_answer(pool: Pool) -> None:
    async with student_transaction(pool, STUDENT_A) as conn:
        await conn.execute(
            "INSERT INTO student_answers (student_id, is_correct) VALUES (%s, true)", (STUDENT_A,)
        )
        assert await answers(conn) == [STUDENT_A, STUDENT_A]


async def test_concurrent_students_stay_isolated(seeded: str) -> None:
    async with AsyncConnectionPool(seeded, min_size=2, max_size=2, open=False) as shared:

        async def read(student: uuid.UUID) -> list[object]:
            async with student_transaction(shared, student) as conn:
                await asyncio.sleep(0.05)  # both transactions are open at the same time
                return await answers(conn)

        seen = await asyncio.gather(*(read(s) for s in [STUDENT_A, STUDENT_B] * 3))

    assert seen == [[STUDENT_A], [STUDENT_B]] * 3


@pytest.mark.parametrize(
    "sql",
    ["SELECT name FROM students", "SELECT * FROM misconceptions", "SELECT * FROM consents"],
    ids=["student names", "authoring tables", "consents"],
)
async def test_the_student_role_cannot_read_beyond_its_grants(pool: Pool, sql: str) -> None:
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        async with student_transaction(pool, STUDENT_A) as conn:
            await conn.execute(sql)


async def test_principal_store_loads_active_roles_and_the_student(
    seeded: str, database_url: str
) -> None:
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES "
            "('uid-a', 'student', 'seed'), ('uid-a', 'faculty', 'seed')"
        )
        conn.execute(
            "UPDATE user_roles SET revoked_at = now(), revoked_by = 'seed' WHERE role = 'faculty'"
        )
    async with AsyncConnectionPool(seeded, min_size=1, max_size=1, open=False) as runtime_pool:
        store = PostgresPrincipalStore(runtime_pool)
        assert await store.load("uid-a") == Principal("uid-a", frozenset({"student"}), STUDENT_A)
        assert await store.load("nobody") == Principal("nobody", frozenset(), None)


@pytest.mark.usefixtures("seeded")
def test_user_roles_rules(database_url: str) -> None:
    with psycopg.connect(database_url, autocommit=True) as conn:
        grant = "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES ('u', 'ops', 'seed')"
        conn.execute(grant)
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute(grant)
        conn.execute("UPDATE user_roles SET revoked_at = now(), revoked_by = 'seed'")
        conn.execute(grant)  # re-granting after a revocation is allowed
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES ('u', 'root', 'x')"
            )
        with pytest.raises(psycopg.errors.CheckViolation):
            conn.execute("UPDATE user_roles SET revoked_at = now() WHERE revoked_at IS NULL")


def test_readyz_reports_the_schema_version(database_url: str, keys: Path) -> None:
    app = create_app(make_settings(keys, database_url=database_url))

    with TestClient(app) as client:
        empty = client.get("/readyz")
        migrate.main(["upgrade", "head"])
        assert client.get("/readyz").json() == {
            "status": "ready",
            "schema_version": "0028",
            "content_version": None,
        }
        migrate.main(["downgrade", "0004"])
        response = client.get("/readyz")

    assert (empty.status_code, empty.json()["detail"]) == (
        503,
        "Schema is at none; this build needs 0028.",
    )
    assert response.status_code == 503
    assert response.json()["detail"] == "Schema is at 0004; this build needs 0028."
