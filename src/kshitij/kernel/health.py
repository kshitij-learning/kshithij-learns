"""Liveness and readiness probes (baseline §12). Readiness also proves the schema is current,
so a revision never serves traffic before its migrations ran (§14)."""

from typing import Literal

import psycopg
from fastapi import APIRouter, Request
from psycopg_pool import PoolTimeout

from kshitij.content.live import LiveVersions, read
from kshitij.kernel.errors import ApiError
from kshitij.kernel.models import StrictModel

router = APIRouter(tags=["health"])


class Health(StrictModel):
    status: Literal["ok"]


class Ready(StrictModel):
    status: Literal["ready"]
    schema_version: str
    content_versions: list[str]


@router.get("/healthz", response_model=Health)
async def healthz() -> Health:
    return Health(status="ok")


@router.get("/readyz", response_model=Ready)
async def readyz(request: Request) -> Ready:
    row: tuple[object, ...] | None = None
    try:
        async with request.app.state.pool.connection(timeout=2) as conn:
            cursor = await conn.execute("SELECT version_num FROM alembic_version")
            row = await cursor.fetchone()
    except psycopg.errors.UndefinedTable:
        pass  # reachable, but never migrated: reported below as schema "none"
    except (psycopg.Error, PoolTimeout) as exc:
        raise ApiError(503, "not_ready", "Database unreachable.") from exc
    expected: str = request.app.state.schema_head
    found = str(row[0]) if row else "none"
    if found != expected:
        raise ApiError(503, "not_ready", f"Schema is at {found}; this build needs {expected}.")
    versions = await _live_content(request)
    return Ready(status="ready", schema_version=found, content_versions=versions)


async def _live_content(request: Request) -> list[str]:
    """Every live version (B48). Each must be published, and prod never serves a fixture (§8)."""
    live: LiveVersions = request.app.state.live
    try:
        async with request.app.state.pool.connection(timeout=2) as conn:
            versions = list((await read(conn, live.pinned)).versions)
            cursor = await conn.execute(
                "SELECT version_id, state, fixture FROM content_versions "
                "WHERE version_id = ANY(%s)",
                (versions,),
            )
            found = {str(r[0]): (r[1], r[2]) for r in await cursor.fetchall()}
    except (psycopg.Error, PoolTimeout) as exc:
        raise ApiError(503, "not_ready", "Database unreachable.") from exc
    for version in versions:
        if version not in found:
            raise ApiError(503, "not_ready", f"Content version {version} does not exist.")
        state, fixture = found[version]
        if state != "published":
            raise ApiError(
                503, "not_ready", f"Content version {version} is {state}, not published."
            )
        if fixture and request.app.state.settings.environment == "prod":
            raise ApiError(503, "not_ready", f"prod refuses fixture content ({version}).")
    return versions
