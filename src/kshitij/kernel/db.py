"""Postgres access: one async pool per service, and the student-scoped transaction (M5)."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from kshitij.kernel.config import Settings

# How long a person's request waits for a free connection before it is told to come back
# (§7.1: exhaustion sheds load). Pipeline steps and model bookkeeping keep the pool's own 30 s:
# giving up there would lose the record of a call already paid for.
WAIT_SECONDS = 2.0


def create_pool(settings: Settings) -> AsyncConnectionPool[AsyncConnection[tuple[object, ...]]]:
    """A closed pool; the app opens it at startup without waiting, so /healthz works even
    while the database is down and /readyz reports it."""
    return AsyncConnectionPool(
        settings.database_url,
        min_size=1,
        max_size=settings.db_pool_max_size,
        open=False,
        kwargs={"options": f"-c statement_timeout={settings.db_statement_timeout_ms}"},
    )


@asynccontextmanager
async def student_transaction(
    pool: AsyncConnectionPool[AsyncConnection[tuple[object, ...]]], student_id: UUID
) -> AsyncIterator[AsyncConnection[tuple[object, ...]]]:
    """A transaction in which row-level security sees only this student's rows.

    set_config(..., true) is SET LOCAL with a bind parameter: it ends with the transaction,
    so the next request on the same pooled connection cannot inherit it (M5).
    """
    async with pool.connection(timeout=WAIT_SECONDS) as conn, conn.transaction():
        await conn.execute(
            "SELECT set_config('app.current_student_id', %s, true)", (str(student_id),)
        )
        yield conn


@asynccontextmanager
async def runtime_transaction(
    pool: AsyncConnectionPool[AsyncConnection[tuple[object, ...]]], student_id: UUID
) -> AsyncIterator[AsyncConnection[tuple[object, ...]]]:
    """A student transaction run as student_api_role (B30 decision 1): its grants decide what
    the runtime may read or write, and row-level security which rows. SET LOCAL ROLE ends
    with the transaction, like the student id."""
    async with student_transaction(pool, student_id) as conn:
        await conn.execute("SET LOCAL ROLE student_api_role")
        yield conn
