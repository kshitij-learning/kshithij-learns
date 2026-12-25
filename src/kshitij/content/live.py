"""Which release of each chapter students are served (baseline §15.5 B48).

An admin's **Go live** in the Studio adds a row to `live_changes`; the newest row of a chapter
says what is live there, or that the chapter is offline. Several chapters are live at once.

`KSHITIJ_CONTENT_VERSION` (the pin) still counts as live for its own chapter until that chapter
has a row of its own, so the switch from the pin never leaves a chapter unserved. It is also
how a fixture version, which can never go live, is served in tests and local runs.

Each process keeps the answer for a few seconds, so a change reaches students without a
redeploy and the hot path stays off the database.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from kshitij.kernel.db import WAIT_SECONDS
from kshitij.layers.base import LayerError
from kshitij.llm.ledger import Pool
from kshitij.review.model import Conn

SECONDS = 5.0
UNSCOPED = ""  # the key of a pinned version that belongs to no chapter (a fixture)
LATEST = (
    "SELECT DISTINCT ON (chapter_id) chapter_id, version_id FROM live_changes "
    "ORDER BY chapter_id, change_id DESC"
)


@dataclass(frozen=True)
class Live:
    """The live version of each chapter that has one."""

    by_chapter: dict[str, str]

    @property
    def versions(self) -> tuple[str, ...]:
        """In chapter order, so every reader sees them in the same order."""
        return tuple(v for _, v in sorted(self.by_chapter.items()))


async def read(conn: Conn, pinned: str | None) -> Live:
    """What is live now, straight from the database."""
    found: dict[str, str | None] = {
        str(r[0]): None if r[1] is None else str(r[1])
        for r in await (await conn.execute(LATEST)).fetchall()
    }
    if pinned is not None:
        row = await (
            await conn.execute(
                "SELECT scope_id FROM content_versions WHERE version_id = %s", (pinned,)
            )
        ).fetchone()
        # A missing version keeps its place here, so /readyz can report it.
        found.setdefault(str(row[0]) if row and row[0] else UNSCOPED, pinned)
    return Live({chapter: v for chapter, v in found.items() if v is not None})


class LiveVersions:
    def __init__(
        self,
        pool: Pool,
        pinned: str | None,
        seconds: float = SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.pool, self.pinned, self.seconds, self.clock = pool, pinned, seconds, clock
        self._held: tuple[float, Live] | None = None

    async def current(self) -> Live:
        """What is live, at most `seconds` old."""
        now = self.clock()
        if self._held is None or now - self._held[0] >= self.seconds:
            async with self.pool.connection(timeout=WAIT_SECONDS) as conn:
                self._held = (now, await read(conn, self.pinned))
        return self._held[1]

    async def change(self, chapter_id: str, version_id: str | None, by: str) -> dict[str, Any]:
        """Serve `version_id` for the chapter, or take it offline (None). Asking for what is
        already so changes nothing and logs nothing."""
        async with self.pool.connection() as conn, conn.transaction():
            # One change of a chapter at a time, so `previous_id` is what it replaced.
            await conn.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 48))", (chapter_id,)
            )
            chapter = await (
                await conn.execute(
                    "SELECT 1 FROM node_manifest WHERE chapter = %s LIMIT 1", (chapter_id,)
                )
            ).fetchone()
            if chapter is None:
                raise LayerError(404, "not_found", f"no chapter {chapter_id}")
            if version_id is not None:
                await _servable(conn, chapter_id, version_id)
            previous = (await read(conn, self.pinned)).by_chapter.get(chapter_id)
            if previous != version_id:
                await conn.execute(
                    "INSERT INTO live_changes (chapter_id, version_id, previous_id, changed_by) "
                    "VALUES (%s, %s, %s, %s)",
                    (chapter_id, version_id, previous, by),
                )
        self._held = None  # this process serves the change at once
        return {
            "chapter_id": chapter_id,
            "version_id": version_id,
            "previous_id": previous,
            "changed": previous != version_id,
        }


async def _servable(conn: Conn, chapter_id: str, version_id: str) -> None:
    """The reasons the database would refuse, each with its own code."""
    row = await (
        await conn.execute(
            "SELECT state, scope_id FROM content_versions WHERE version_id = %s", (version_id,)
        )
    ).fetchone()
    if row is None or row[1] != chapter_id:
        raise LayerError(404, "not_found", f"{chapter_id} has no release {version_id}")
    if row[0] != "published":
        raise LayerError(409, "not_published", f"{version_id} is {row[0]}, not published")


async def history(conn: Conn, chapter_id: str) -> list[dict[str, Any]]:
    """The chapter's latest changes, newest first."""
    rows = await (
        await conn.execute(
            "SELECT version_id, previous_id, changed_by, changed_at FROM live_changes "
            "WHERE chapter_id = %s ORDER BY change_id DESC LIMIT 20",
            (chapter_id,),
        )
    ).fetchall()
    keys = ("version_id", "previous_id", "changed_by", "changed_at")
    return [dict(zip(keys, r, strict=True)) for r in rows]
