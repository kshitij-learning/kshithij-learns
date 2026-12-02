"""The node manifest and per-layer state (baseline §6.1, §11; B07).

The manifest is the one node list. Locking a subject freezes its node list: layer runs start
only from a locked manifest, and a locked subject takes no new nodes. Layer approval is the
faculty's (B41); `set_layer` is the one write path and records who made the change.
"""

import datetime
from dataclasses import dataclass
from typing import Any, Literal

from kshitij.explain.window import decode_cursor, encode_cursor
from kshitij.llm.ledger import Pool

LayerState = Literal["pending", "staged", "approved", "rejected"]
MAX_PAGE = 500


class ManifestError(ValueError):
    pass


@dataclass(frozen=True)
class ManifestNode:
    concept_id: str
    subject: str
    chapter: str
    topic_group: str
    position: int


@dataclass(frozen=True)
class Lock:
    subject: str
    locked_at: datetime.datetime
    locked_by: str
    nodes: int


@dataclass(frozen=True)
class Layer:
    layer: str
    state: str
    updated_by: str
    updated_at: datetime.datetime


class Manifest:
    def __init__(self, pool: Pool) -> None:
        self.pool = pool

    async def add(self, node: ManifestNode) -> None:
        async with self.pool.connection() as conn, conn.transaction():
            if await self._locked(conn, node.subject):
                raise ManifestError(f"the manifest for {node.subject} is locked")
            await conn.execute(
                "INSERT INTO node_manifest (concept_id, subject, chapter, topic_group, position) "
                "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (concept_id) DO UPDATE SET "
                "subject = EXCLUDED.subject, chapter = EXCLUDED.chapter, "
                "topic_group = EXCLUDED.topic_group, position = EXCLUDED.position",
                (node.concept_id, node.subject, node.chapter, node.topic_group, node.position),
            )

    async def lock(self, subject: str, by: str) -> Lock:
        """Freeze the subject's node list; locking twice returns the first lock."""
        async with self.pool.connection() as conn, conn.transaction():
            count = await (
                await conn.execute(
                    "SELECT count(*) FROM node_manifest WHERE subject = %s", (subject,)
                )
            ).fetchone()
            nodes = int(count[0]) if count else 0
            if nodes == 0:
                raise ManifestError(f"the manifest for {subject} has no nodes")
            await conn.execute(
                "INSERT INTO manifest_locks (subject, locked_by) VALUES (%s, %s) "
                "ON CONFLICT (subject) DO NOTHING",
                (subject, by),
            )
            row = await (
                await conn.execute(
                    "SELECT subject, locked_at, locked_by FROM manifest_locks WHERE subject = %s",
                    (subject,),
                )
            ).fetchone()
        assert row is not None  # noqa: S101 - inserted or already present
        return Lock(row[0], row[1], row[2], nodes)

    async def nodes(
        self,
        subject: str | None = None,
        chapter: str | None = None,
        limit: int = 200,
        cursor: str | None = None,
    ) -> tuple[list[ManifestNode], dict[str, Lock | None], str | None]:
        after = decode_cursor(cursor)
        size = max(1, min(limit, MAX_PAGE))
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT concept_id, subject, chapter, topic_group, position FROM node_manifest "
                    "WHERE (%(s)s::text IS NULL OR subject = %(s)s) "
                    "AND (%(c)s::text IS NULL OR chapter = %(c)s) "
                    "AND (%(after)s::text IS NULL OR concept_id > %(after)s) "
                    "ORDER BY concept_id LIMIT %(limit)s",
                    {
                        "s": subject,
                        "c": chapter,
                        "after": after["id"] if after else None,
                        "limit": size + 1,
                    },
                )
            ).fetchall()
            page = [ManifestNode(*r) for r in rows[:size]]
            subjects = sorted({n.subject for n in page})
            locks_rows = await (
                await conn.execute(
                    "SELECT l.subject, l.locked_at, l.locked_by, count(n.concept_id) "
                    "FROM manifest_locks l JOIN node_manifest n USING (subject) "
                    "WHERE l.subject = ANY(%s) GROUP BY 1, 2, 3",
                    (subjects,),
                )
            ).fetchall()
        locks: dict[str, Lock | None] = {s: None for s in subjects}
        locks.update({r[0]: Lock(r[0], r[1], r[2], int(r[3])) for r in locks_rows})
        more = len(rows) > size
        return page, locks, encode_cursor({"id": page[-1].concept_id}) if more else None

    async def layer_states(self, concept_ids: list[str]) -> dict[str, dict[str, str]]:
        """Each node's layer states (layer -> state), for the Studio's manifest board (B41)."""
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT scope_id, layer, state FROM layer_status "
                    "WHERE scope_type = 'node' AND scope_id = ANY(%s) ORDER BY scope_id, layer",
                    (concept_ids,),
                )
            ).fetchall()
        out: dict[str, dict[str, str]] = {c: {} for c in concept_ids}
        for scope_id, layer, state in rows:
            out[str(scope_id)][str(layer)] = str(state)
        return out

    async def layers(self, concept_id: str) -> tuple[ManifestNode, list[Layer]]:
        async with self.pool.connection() as conn:
            node = await (
                await conn.execute(
                    "SELECT concept_id, subject, chapter, topic_group, position FROM node_manifest "
                    "WHERE concept_id = %s",
                    (concept_id,),
                )
            ).fetchone()
            if node is None:
                raise LookupError(f"{concept_id} is not in the manifest")
            rows = await (
                await conn.execute(
                    "SELECT layer, state, updated_by, updated_at FROM layer_status "
                    "WHERE scope_type = 'node' AND scope_id = %s ORDER BY layer",
                    (concept_id,),
                )
            ).fetchall()
        return ManifestNode(*node), [Layer(*r) for r in rows]

    async def set_layer(
        self,
        scope: Literal["node", "subject"],
        scope_id: str,
        layer: str,
        state: LayerState,
        by: str,
    ) -> None:
        async with self.pool.connection() as conn:
            await write_layer(conn, scope, scope_id, layer, state, by)

    @staticmethod
    async def _locked(conn: Any, subject: str) -> bool:
        row = await (
            await conn.execute("SELECT 1 FROM manifest_locks WHERE subject = %s", (subject,))
        ).fetchone()
        return row is not None


async def write_layer(
    conn: Any,
    scope: Literal["node", "subject"],
    scope_id: str,
    layer: str,
    state: LayerState,
    by: str,
) -> None:
    """`Manifest.set_layer` on a connection the caller holds (B08's review actions), so the
    layer state commits with the action that decided it."""
    await conn.execute(
        "INSERT INTO layer_status (scope_type, scope_id, layer, state, updated_by) "
        "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (scope_type, scope_id, layer) "
        "DO UPDATE SET state = EXCLUDED.state, updated_by = EXCLUDED.updated_by, "
        "updated_at = now()",
        (scope, scope_id, layer, state, by),
    )
