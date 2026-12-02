"""The review queue (baseline §6.2, §9.2; B08).

`submit` stages a draft (and marks its layer `staged`). `act` approves, edits or rejects one
pending item: in one transaction it updates the item, appends the audit row, sets the layer
state, writes a `review` decision and runs the kind's `apply` hook, so either all of it
happens or none of it does. The item row is locked first, so of two concurrent actions one
wins and the other gets a conflict. An item's `version` is checked on every action, so an
action taken on a stale view of the item is refused.
"""

import json
from typing import Any, Literal, cast
from uuid import UUID

import psycopg

from kshitij.explain.window import decode_cursor, encode_cursor
from kshitij.llm.ledger import Decision, Pool, insert_decision
from kshitij.orchestrator.manifest import LayerState, write_layer
from kshitij.review.model import (
    ACTION_COLUMNS,
    ITEM_COLUMNS,
    REJECT_CODES,
    Action,
    ActionName,
    Conn,
    Draft,
    Item,
    ReviewConflict,
    ReviewError,
    ReviewKind,
    UnknownItem,
)
from kshitij.review.patch import json_patch

MAX_PAGE = 200
OUTCOME = {"approve": "approved", "edit": "edited", "reject": "rejected"}


class ReviewQueue:
    def __init__(self, pool: Pool, kinds: dict[str, ReviewKind]) -> None:
        self.pool = pool
        self.kinds = kinds

    async def submit(self, draft: Draft) -> UUID:
        if draft.kind not in self.kinds:
            raise ReviewError(f"no review kind {draft.kind!r} is registered")
        scoped = (draft.layer, draft.scope_type, draft.scope_id)
        if any(x is None for x in scoped) and any(x is not None for x in scoped):
            raise ReviewError("layer, scope_type and scope_id are set together or not at all")
        async with self.pool.connection() as conn, conn.transaction():
            try:
                row = await (
                    await conn.execute(
                        "INSERT INTO review_items (kind, subject, layer, scope_type, scope_id, "
                        "concept_id, entity_type, entity_id, draft, source_ref, flags, "
                        "submitted_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                        "RETURNING item_id",
                        (
                            draft.kind,
                            draft.subject,
                            draft.layer,
                            draft.scope_type,
                            draft.scope_id,
                            draft.concept_id,
                            draft.entity_type,
                            draft.entity_id,
                            json.dumps(draft.payload),
                            json.dumps(draft.source_ref) if draft.source_ref else None,
                            json.dumps(list(draft.flags)),
                            draft.submitted_by,
                        ),
                    )
                ).fetchone()
            except psycopg.errors.UniqueViolation as exc:
                raise ReviewConflict(
                    f"{draft.entity_type}:{draft.entity_id} already has a pending {draft.kind} item"
                ) from exc
            if draft.layer and draft.scope_type and draft.scope_id:
                await write_layer(
                    conn,
                    draft.scope_type,
                    draft.scope_id,
                    draft.layer,
                    "staged",
                    draft.submitted_by,
                )
        assert row is not None  # noqa: S101 - INSERT ... RETURNING
        return UUID(str(row[0]))

    async def pending(self, kind: str, entity_type: str, entity_id: str) -> bool:
        """Whether this entity already waits for review under this kind (B18: a re-run of the
        build loop then does nothing)."""
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute(
                    "SELECT 1 FROM review_items WHERE kind = %s AND entity_type = %s "
                    "AND entity_id = %s AND state = 'pending'",
                    (kind, entity_type, entity_id),
                )
            ).fetchone()
        return row is not None

    async def act(
        self,
        item_id: UUID,
        action: ActionName,
        actor: str,
        version: int,
        payload: dict[str, Any] | None = None,
        reason: str | None = None,
        reason_code: str | None = None,
    ) -> Item:
        async with self.pool.connection() as conn, conn.transaction():
            item = await self._locked(conn, item_id)
            if item.state != "pending":
                raise ReviewConflict(f"item {item_id} is already {item.state}")
            if item.version != version:
                raise ReviewConflict(
                    f"item {item_id} is at version {item.version}, not {version}; reload it"
                )
            kind = self.kinds.get(item.kind)
            if kind is None:
                raise ReviewConflict(f"no review kind {item.kind!r} is registered")
            final, diff = self._outcome(kind, item, action, payload, reason, reason_code)
            row = await (
                await conn.execute(
                    f"UPDATE review_items SET state = %s, final = %s, version = version + 1, "  # noqa: S608 - fixed column list
                    f"decided_by = %s, decided_at = now() WHERE item_id = %s "
                    f"RETURNING {ITEM_COLUMNS}",
                    (
                        OUTCOME[action],
                        json.dumps(final) if final is not None else None,
                        actor,
                        item_id,
                    ),
                )
            ).fetchone()
            assert row is not None  # noqa: S101 - the row is locked
            decided = Item(*row)
            await conn.execute(
                "INSERT INTO review_actions (item_id, action, version, actor, diff, reason, "
                "reason_code) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (
                    item_id,
                    action,
                    version,
                    actor,
                    json.dumps(diff) if diff is not None else None,
                    reason,
                    reason_code,
                ),
            )
            if item.layer and item.scope_type and item.scope_id:
                state: LayerState = "rejected" if action == "reject" else "approved"
                scope = cast(Literal["node", "subject"], item.scope_type)  # the table's CHECK
                await write_layer(conn, scope, item.scope_id, item.layer, state, actor)
            await insert_decision(
                conn, _decision(decided, action, actor, diff, reason, reason_code)
            )
            if kind.apply is not None:
                await kind.apply(conn, decided)
        return decided

    @staticmethod
    def _outcome(
        kind: ReviewKind,
        item: Item,
        action: ActionName,
        payload: dict[str, Any] | None,
        reason: str | None,
        reason_code: str | None,
    ) -> tuple[dict[str, Any] | None, list[dict[str, Any]] | None]:
        """The final payload and the edit's diff. Nothing is approved that fails its kind's
        validator: a flagged draft has to be edited or rejected."""
        if action == "reject":
            if reason_code not in REJECT_CODES:
                raise ReviewError(
                    f"a rejection needs a reason code, one of {', '.join(REJECT_CODES)}"
                )
            if not reason or not reason.strip():
                raise ReviewError("a rejection needs a reason")
            return None, None
        final = item.draft if action == "approve" else payload
        if final is None:
            raise ReviewError("an edit needs the edited payload")
        if action == "edit" and final == item.draft:
            raise ReviewError("the edit changes nothing; approve the item instead")
        errors = kind.validate(final)
        if errors:
            raise ReviewError("; ".join(errors))
        return final, json_patch(item.draft, final) if action == "edit" else None

    async def get(self, item_id: UUID) -> tuple[Item, list[Action]]:
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute(
                    f"SELECT {ITEM_COLUMNS} FROM review_items WHERE item_id = %s",  # noqa: S608 - fixed column list
                    (item_id,),
                )
            ).fetchone()
            if row is None:
                raise UnknownItem(f"no review item {item_id}")
            actions = await (
                await conn.execute(
                    f"SELECT {ACTION_COLUMNS} FROM review_actions WHERE item_id = %s "  # noqa: S608 - fixed column list
                    "ORDER BY created_at, version",
                    (item_id,),
                )
            ).fetchall()
        return Item(*row), [Action(*a) for a in actions]

    async def items(
        self,
        *,
        state: str | None = "pending",
        kind: str | None = None,
        subject: str | None = None,
        layer: str | None = None,
        concept_id: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> tuple[list[Item], str | None]:
        """Oldest first, so the queue is worked in arrival order."""
        after = decode_cursor(cursor)
        size = max(1, min(limit, MAX_PAGE))
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    f"SELECT {ITEM_COLUMNS} FROM review_items "  # noqa: S608 - fixed column list
                    "WHERE (%(state)s::text IS NULL OR state = %(state)s) "
                    "AND (%(kind)s::text IS NULL OR kind = %(kind)s) "
                    "AND (%(subject)s::text IS NULL OR subject = %(subject)s) "
                    "AND (%(layer)s::text IS NULL OR layer = %(layer)s) "
                    "AND (%(concept)s::text IS NULL OR concept_id = %(concept)s) "
                    "AND (%(t)s::timestamptz IS NULL OR (created_at, item_id) > "
                    "(%(t)s::timestamptz, %(id)s::uuid)) "
                    "ORDER BY created_at, item_id LIMIT %(limit)s",
                    {
                        "state": state,
                        "kind": kind,
                        "subject": subject,
                        "layer": layer,
                        "concept": concept_id,
                        "t": after.get("t") if after else None,
                        "id": after.get("id") if after else None,
                        "limit": size + 1,
                    },
                )
            ).fetchall()
        page = [Item(*r) for r in rows[:size]]
        more = len(rows) > size
        last = page[-1] if page else None
        next_cursor = (
            encode_cursor({"t": last.created_at.isoformat(), "id": str(last.item_id)})
            if more and last
            else None
        )
        return page, next_cursor

    @staticmethod
    async def _locked(conn: Conn, item_id: UUID) -> Item:
        row = await (
            await conn.execute(
                f"SELECT {ITEM_COLUMNS} FROM review_items WHERE item_id = %s FOR UPDATE",  # noqa: S608 - fixed column list
                (item_id,),
            )
        ).fetchone()
        if row is None:
            raise UnknownItem(f"no review item {item_id}")
        return Item(*row)


def _decision(
    item: Item,
    action: ActionName,
    actor: str,
    diff: list[dict[str, Any]] | None,
    reason: str | None,
    reason_code: str | None,
) -> Decision:
    return Decision(
        kind="review",
        entity_type=item.entity_type,
        entity_id=item.entity_id,
        outcome=OUTCOME[action],
        actor=f"user:{actor}",
        reason=reason,
        alternatives={
            "item_id": str(item.item_id),
            "review_kind": item.kind,
            "layer": item.layer,
            "diff": diff,
            "reason_code": reason_code,
        },
        inputs_ref=(f"review_item:{item.item_id}",),
    )
