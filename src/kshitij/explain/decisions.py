"""The decision log (baseline §9.2; B06): listing, and the explain chain.

`explain` starts from one entity, collects its decisions, then the entities those decisions
name in inputs_ref, and so on, at most MAX_DEPTH steps back; each entity on the way comes
with the model calls that produced it and their cost. A cycle is followed once.
"""

import datetime
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any
from uuid import UUID

from kshitij.explain.window import BadQuery, Window, decode_cursor, encode_cursor, entity_ref
from kshitij.llm.ledger import Pool

MAX_DEPTH = 10
MAX_PAGE = 200

COLUMNS = (
    "decision_id, trace_id, kind, entity_type, entity_id, inputs_ref, outcome, confidence, "
    "reason, alternatives, actor, prompt_version, call_id, created_at"
)


@dataclass(frozen=True)
class DecisionRow:
    decision_id: UUID
    trace_id: str | None
    kind: str
    entity_type: str
    entity_id: str
    inputs_ref: list[str]
    outcome: str
    confidence: Decimal | None
    reason: str | None
    alternatives: Any
    actor: str
    prompt_version: str | None
    call_id: UUID | None
    created_at: datetime.datetime


@dataclass(frozen=True)
class EntityCost:
    entity_type: str
    entity_id: str
    depth: int
    calls: int
    cost_usd: Decimal


@dataclass(frozen=True)
class Explanation:
    entity_type: str
    entity_id: str
    decisions: list[tuple[int, DecisionRow]]  # (depth, decision)
    entities: list[EntityCost]
    cost_usd: Decimal
    truncated: bool  # the chain went deeper than MAX_DEPTH
    unreadable_refs: list[str] = field(default_factory=list)


class Decisions:
    def __init__(self, pool: Pool) -> None:
        self.pool = pool

    async def list(
        self,
        window: Window,
        kind: str | None = None,
        entity: str | None = None,
        trace_id: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> tuple[list[DecisionRow], str | None]:
        """Newest first; the cursor is the last row's (created_at, decision_id)."""
        entity_type, entity_id = entity_ref(entity) if entity else (None, None)
        after = decode_cursor(cursor)
        params: dict[str, Any] = {
            "start": window.start,
            "end": window.end,
            "kind": kind,
            "etype": entity_type,
            "eid": entity_id,
            "trace": trace_id,
            "at": after["at"] if after else None,
            "id": after["id"] if after else None,
            "limit": max(1, min(limit, MAX_PAGE)) + 1,
        }
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    f"SELECT {COLUMNS} FROM decision_log "  # noqa: S608 - fixed column list
                    "WHERE created_at >= %(start)s AND created_at < %(end)s "
                    "AND (%(kind)s::text IS NULL OR kind = %(kind)s) "
                    "AND (%(etype)s::text IS NULL OR (entity_type = %(etype)s "
                    "     AND entity_id = %(eid)s)) "
                    "AND (%(trace)s::text IS NULL OR trace_id = %(trace)s) "
                    "AND (%(at)s::timestamptz IS NULL "
                    "     OR (created_at, decision_id) < (%(at)s, %(id)s::uuid)) "
                    "ORDER BY created_at DESC, decision_id DESC LIMIT %(limit)s",
                    params,
                )
            ).fetchall()
        page = [DecisionRow(*row) for row in rows[: params["limit"] - 1]]
        more = len(rows) == params["limit"]
        next_cursor = (
            encode_cursor({"at": page[-1].created_at.isoformat(), "id": str(page[-1].decision_id)})
            if more
            else None
        )
        return page, next_cursor

    async def explain(self, entity: str) -> Explanation:
        root = entity_ref(entity)
        seen: dict[tuple[str, str], int] = {root: 0}
        frontier = [root]
        found: list[tuple[int, DecisionRow]] = []
        unreadable: list[str] = []
        depth = 0
        truncated = False
        async with self.pool.connection() as conn:
            while frontier:
                rows = await (
                    await conn.execute(
                        f"SELECT {COLUMNS} FROM decision_log "  # noqa: S608 - fixed column list
                        "WHERE (entity_type, entity_id) IN "
                        "(SELECT * FROM unnest(%s::text[], %s::text[])) "
                        "ORDER BY created_at, decision_id",
                        ([t for t, _ in frontier], [i for _, i in frontier]),
                    )
                ).fetchall()
                next_frontier: list[tuple[str, str]] = []
                for row in rows:
                    decision = DecisionRow(*row)
                    found.append((depth, decision))
                    for ref in decision.inputs_ref:
                        try:
                            key = entity_ref(ref)
                        except BadQuery:
                            unreadable.append(ref)
                            continue
                        if key not in seen:
                            seen[key] = depth + 1
                            next_frontier.append(key)
                if next_frontier and depth + 1 > MAX_DEPTH:
                    truncated = True
                    for key in next_frontier:
                        del seen[key]
                    break
                frontier = next_frontier
                depth += 1
            costs = await (
                await conn.execute(
                    "SELECT e.t, e.i, count(c.call_id), coalesce(sum(c.cost_usd), 0) "
                    "FROM unnest(%s::text[], %s::text[]) AS e(t, i) "
                    "LEFT JOIN llm_calls c ON c.entity_type = e.t AND c.entity_id = e.i "
                    "GROUP BY e.t, e.i",
                    ([t for t, _ in seen], [i for _, i in seen]),
                )
            ).fetchall()
        entities = sorted(
            (EntityCost(t, i, seen[(t, i)], n, Decimal(cost)) for t, i, n, cost in costs),
            key=lambda e: (e.depth, e.entity_type, e.entity_id),
        )
        return Explanation(
            root[0],
            root[1],
            found,
            entities,
            sum((e.cost_usd for e in entities), Decimal(0)),
            truncated,
            unreadable,
        )
