"""The review queue against a real Postgres (B08): the state machine, versions and races, the
edit diff, layer state and decisions written in one transaction, the audit trail's
protection, stats, and staged content kept from the runtime role."""

import asyncio
import datetime
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from psycopg_pool import AsyncConnectionPool

from kshitij.db import migrate
from kshitij.explain.window import BadQuery, Window
from kshitij.llm.ledger import Pool
from kshitij.review.model import (
    DUMMY_KINDS,
    Conn,
    Draft,
    Item,
    ReviewConflict,
    ReviewError,
    ReviewKind,
    UnknownItem,
)
from kshitij.review.queue import ReviewQueue
from kshitij.review.stats import review_stats

RUNTIME_USER = "kshitij_review_runtime_test"
RUNTIME_PASSWORD = "runtime-test-only"  # noqa: S105 - throwaway role in a test container


@pytest.fixture
async def pool(database_url: str) -> AsyncIterator[Pool]:
    migrate.main(["upgrade", "head"])
    async with AsyncConnectionPool(database_url, min_size=1, max_size=6, open=False) as p:
        yield p


def draft(entity_id: str = "K1", **overrides: Any) -> Draft:
    fields: dict[str, Any] = {
        "kind": "dummy",
        "subject": "Mathematics",
        "entity_type": "concept",
        "entity_id": entity_id,
        "payload": {"text": f"draft for {entity_id}", "level": 1},
        "submitted_by": "system",
        "layer": "dummy_b",
        "scope_type": "node",
        "scope_id": entity_id,
        "concept_id": entity_id,
        "source_ref": {"page": 4},
    }
    fields.update(overrides)
    return Draft(**fields)


def rows(database_url: str, sql: str) -> list[tuple[Any, ...]]:
    with psycopg.connect(database_url) as conn:
        return conn.execute(sql).fetchall()


async def test_submit_stages_the_layer_and_one_draft_per_entity_waits(
    pool: Pool, database_url: str
) -> None:
    queue = ReviewQueue(pool, dict(DUMMY_KINDS))
    first = await queue.submit(draft())
    with pytest.raises(ReviewConflict, match="already has a pending dummy item"):
        await queue.submit(draft())
    with pytest.raises(ReviewError, match="no review kind 'l5'"):
        await queue.submit(draft(kind="l5"))
    with pytest.raises(ReviewError, match="set together"):
        await queue.submit(draft("K2", layer=None))
    unscoped = await queue.submit(draft("K3", layer=None, scope_type=None, scope_id=None))

    item, actions = await queue.get(first)
    assert (item.state, item.version, item.draft["level"], actions) == ("pending", 1, 1, [])
    assert rows(database_url, "SELECT scope_id, layer, state FROM layer_status") == [
        ("K1", "dummy_b", "staged")
    ]
    assert (await queue.get(unscoped))[0].layer is None
    with pytest.raises(UnknownItem):
        await queue.get(uuid4())


async def test_approve_edit_and_reject_each_decide_once_with_audit_layer_and_decision(
    pool: Pool, database_url: str
) -> None:
    queue = ReviewQueue(pool, dict(DUMMY_KINDS))
    ids = [await queue.submit(draft(k)) for k in ("K1", "K2", "K3")]

    approved = await queue.act(ids[0], "approve", "fac-1", 1)
    edited = await queue.act(
        ids[1], "edit", "fac-1", 1, payload={"text": "fixed wording", "level": 1, "tag": "x"}
    )
    rejected = await queue.act(
        ids[2], "reject", "fac-2", 1, reason="wrong concept", reason_code="wrong_concept"
    )

    assert (approved.state, approved.final, approved.version) == (
        "approved",
        {"text": "draft for K1", "level": 1},
        2,
    )
    assert (edited.state, edited.final, edited.decided_by) == (
        "edited",
        {"text": "fixed wording", "level": 1, "tag": "x"},
        "fac-1",
    )
    assert (rejected.state, rejected.final) == ("rejected", None)
    _, audit = await queue.get(ids[1])
    assert [(x.action, x.version, x.actor, x.diff) for x in audit] == [
        (
            "edit",
            1,
            "fac-1",
            [
                {"op": "add", "path": "/tag", "value": "x"},
                {"op": "replace", "path": "/text", "value": "fixed wording"},
            ],
        )
    ]
    _, audit = await queue.get(ids[2])
    assert [(x.reason, x.reason_code) for x in audit] == [("wrong concept", "wrong_concept")]
    assert rows(
        database_url, "SELECT scope_id, state, updated_by FROM layer_status ORDER BY 1"
    ) == [
        ("K1", "approved", "fac-1"),
        ("K2", "approved", "fac-1"),
        ("K3", "rejected", "fac-2"),
    ]
    decisions = rows(
        database_url,
        "SELECT entity_id, outcome, actor, reason, inputs_ref, alternatives->>'review_kind' "
        "FROM decision_log WHERE kind = 'review' ORDER BY entity_id",
    )
    assert decisions == [
        ("K1", "approved", "user:fac-1", None, [f"review_item:{ids[0]}"], "dummy"),
        ("K2", "edited", "user:fac-1", None, [f"review_item:{ids[1]}"], "dummy"),
        ("K3", "rejected", "user:fac-2", "wrong concept", [f"review_item:{ids[2]}"], "dummy"),
    ]
    # A decided entity may be drafted again.
    assert await queue.submit(draft("K3"))


async def test_illegal_transitions_and_bad_actions_are_refused(pool: Pool) -> None:
    queue = ReviewQueue(pool, dict(DUMMY_KINDS))
    item_id = await queue.submit(draft())
    flagged = await queue.submit(draft("K2", payload={"text": " "}, flags=({"rule": "text"},)))

    with pytest.raises(ReviewConflict, match="at version 1, not 2"):
        await queue.act(item_id, "approve", "fac-1", 2)
    with pytest.raises(ReviewError, match="needs a reason code, one of factually_wrong"):
        await queue.act(item_id, "reject", "fac-1", 1, reason="no code")
    with pytest.raises(ReviewError, match="needs a reason code"):
        await queue.act(item_id, "reject", "fac-1", 1, reason="x", reason_code="off_topic")
    with pytest.raises(ReviewError, match=r"needs a reason$"):
        await queue.act(item_id, "reject", "fac-1", 1, reason="  ", reason_code="other")
    with pytest.raises(ReviewError, match="needs the edited payload"):
        await queue.act(item_id, "edit", "fac-1", 1)
    with pytest.raises(ReviewError, match="changes nothing"):
        await queue.act(item_id, "edit", "fac-1", 1, payload={"text": "draft for K1", "level": 1})
    with pytest.raises(ReviewError, match="text: a non-empty string"):
        await queue.act(item_id, "edit", "fac-1", 1, payload={"text": ""})
    with pytest.raises(ReviewError, match="text: a non-empty string"):  # a flagged draft
        await queue.act(flagged, "approve", "fac-1", 1)
    with pytest.raises(UnknownItem):
        await queue.act(uuid4(), "approve", "fac-1", 1)

    await queue.act(item_id, "approve", "fac-1", 1)
    for action in ("approve", "edit", "reject"):
        with pytest.raises(ReviewConflict, match="already approved"):
            await queue.act(
                item_id, action, "fac-1", 2, payload={"text": "y"}, reason="r", reason_code="other"
            )
    edited = await queue.act(flagged, "edit", "fac-1", 1, payload={"text": "now valid"})
    assert edited.state == "edited"
    without_kind = ReviewQueue(pool, {})
    other = await queue.submit(draft("K9"))
    with pytest.raises(ReviewConflict, match="no review kind 'dummy'"):
        await without_kind.act(other, "approve", "fac-1", 1)


async def test_two_concurrent_actions_decide_an_item_once(pool: Pool, database_url: str) -> None:
    queue = ReviewQueue(pool, dict(DUMMY_KINDS))
    item_id = await queue.submit(draft())

    results = await asyncio.gather(
        queue.act(item_id, "approve", "fac-1", 1),
        queue.act(item_id, "reject", "fac-2", 1, reason="no", reason_code="other"),
        return_exceptions=True,
    )

    assert sorted(type(x).__name__ for x in results) == ["Item", "ReviewConflict"]
    assert rows(database_url, "SELECT count(*) FROM review_actions") == [(1,)]
    assert rows(database_url, "SELECT count(*) FROM decision_log WHERE kind = 'review'") == [(1,)]


async def test_a_failing_apply_hook_rolls_the_whole_action_back(
    pool: Pool, database_url: str
) -> None:
    applied: list[Item] = []

    async def apply(conn: Conn, item: Item) -> None:
        applied.append(item)
        if item.entity_id == "K2":
            raise RuntimeError("the content table refused the row")
        await conn.execute("SELECT 1")

    kinds = {"dummy": ReviewKind("dummy", DUMMY_KINDS["dummy"].validate, apply)}
    queue = ReviewQueue(pool, kinds)
    good, bad = await queue.submit(draft("K1")), await queue.submit(draft("K2"))

    await queue.act(good, "approve", "fac-1", 1)
    with pytest.raises(RuntimeError, match="refused the row"):
        await queue.act(bad, "approve", "fac-1", 1)

    assert [i.state for i in applied] == ["approved", "approved"]
    assert (await queue.get(bad))[0].state == "pending"
    assert rows(database_url, "SELECT scope_id, state FROM layer_status ORDER BY 1") == [
        ("K1", "approved"),
        ("K2", "staged"),
    ]
    assert rows(database_url, "SELECT count(*) FROM review_actions") == [(1,)]
    assert rows(database_url, "SELECT count(*) FROM decision_log") == [(1,)]


async def test_the_table_refuses_unknown_or_missing_reject_codes(
    pool: Pool, database_url: str
) -> None:
    item_id = await ReviewQueue(pool, dict(DUMMY_KINDS)).submit(draft())
    for code in ("off_topic", None):
        with psycopg.connect(database_url) as conn, pytest.raises(psycopg.errors.CheckViolation):
            conn.execute(
                "INSERT INTO review_actions (item_id, action, version, actor, reason, reason_code) "
                "VALUES (%s, 'reject', 1, 'fac-1', 'x', %s)",
                (item_id, code),
            )


async def test_the_audit_trail_cannot_be_rewritten(pool: Pool, database_url: str) -> None:
    queue = ReviewQueue(pool, dict(DUMMY_KINDS))
    await queue.act(await queue.submit(draft()), "approve", "fac-1", 1)

    for sql in (
        "UPDATE review_actions SET actor = 'someone-else'",
        "DELETE FROM review_actions",
        "TRUNCATE review_actions CASCADE",
    ):
        with (
            psycopg.connect(database_url) as conn,
            pytest.raises(psycopg.errors.RaiseException, match="append-only"),
        ):
            conn.execute(sql)
    assert rows(database_url, "SELECT actor FROM review_actions") == [("fac-1",)]


async def test_staged_items_are_invisible_to_the_runtime_role(
    pool: Pool, database_url: str
) -> None:
    queue = ReviewQueue(pool, dict(DUMMY_KINDS))
    await queue.submit(draft())
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute(
            f"""DO $$ BEGIN
                  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{RUNTIME_USER}') THEN
                    CREATE ROLE {RUNTIME_USER} LOGIN PASSWORD '{RUNTIME_PASSWORD}'
                      IN ROLE student_api_role;
                  END IF;
                END $$"""
        )
    head, tail = database_url.split("://", 1)
    runtime_url = f"{head}://{RUNTIME_USER}:{RUNTIME_PASSWORD}@{tail.split('@', 1)[1]}"

    for table in ("review_items", "review_actions"):
        with (
            psycopg.connect(runtime_url) as conn,
            pytest.raises(psycopg.errors.InsufficientPrivilege),
        ):
            conn.execute(f"SELECT * FROM {table}")  # noqa: S608 - fixed table names


async def test_listing_filters_and_pages_oldest_first(pool: Pool) -> None:
    queue = ReviewQueue(pool, dict(DUMMY_KINDS))
    ids = [await queue.submit(draft(f"K{n}")) for n in range(1, 6)]
    await queue.submit(draft("P1", subject="Physics", layer="dummy_c", scope_id="P1"))
    await queue.act(ids[0], "approve", "fac-1", 1)

    first, cursor = await queue.items(subject="Mathematics", limit=2)
    second, end = await queue.items(subject="Mathematics", limit=2, cursor=cursor)

    assert [i.item_id for i in first + second] == ids[1:]
    assert end is None
    assert [i.entity_id for i in (await queue.items(layer="dummy_c"))[0]] == ["P1"]
    assert [i.entity_id for i in (await queue.items(state="approved"))[0]] == ["K1"]
    assert len((await queue.items(state=None, kind="dummy", limit=500))[0]) == 6
    assert [i.entity_id for i in (await queue.items(concept_id="K3"))[0]] == ["K3"]
    with pytest.raises(BadQuery):
        await queue.items(cursor="garbage!")


async def test_stats_count_the_queue_and_reviewer_throughput(pool: Pool, database_url: str) -> None:
    queue = ReviewQueue(pool, dict(DUMMY_KINDS))
    ids = [await queue.submit(draft(f"K{n}")) for n in range(1, 7)]
    await queue.submit(draft("P1", subject="Physics", scope_id="P1"))
    with psycopg.connect(database_url, autocommit=True) as conn:  # age the pending items
        conn.execute(
            "UPDATE review_items SET created_at = now() - make_interval(hours => "
            "CASE entity_id WHEN 'K5' THEN 10 WHEN 'K6' THEN 2 ELSE 1 END)"
        )
    await queue.act(ids[0], "approve", "fac-1", 1)
    await queue.act(ids[1], "approve", "fac-1", 1)
    await queue.act(ids[2], "edit", "fac-1", 1, payload={"text": "better"})
    await queue.act(ids[3], "reject", "fac-2", 1, reason="same as K1", reason_code="duplicate")
    with psycopg.connect(database_url, autocommit=True) as conn:  # fac-1 worked in 2 hours
        conn.execute(
            "ALTER TABLE review_actions DISABLE TRIGGER review_actions_no_update_or_delete"
        )
        conn.execute(
            "UPDATE review_actions SET created_at = created_at - interval '3 hours' "
            "WHERE item_id = %s",
            (ids[0],),
        )

    today = datetime.datetime.now(datetime.UTC).date()
    groups, reviewers = await review_stats(pool, Window.of(None, None, today), "Mathematics")

    (math,) = groups
    assert (math.subject, math.layer, math.pending, math.approved, math.edited, math.rejected) == (
        "Mathematics",
        "dummy_b",
        2,
        2,
        1,
        1,
    )
    assert math.rejected_by_code == {"duplicate": 1}
    assert 10 * 3600 <= (math.oldest_pending_seconds or 0) < 10 * 3600 + 60
    assert 6 * 3600 <= (math.median_pending_seconds or 0) < 6 * 3600 + 60
    assert (str(math.rate(math.approved)), str(math.rate(math.rejected))) == ("0.500", "0.250")
    assert [(r.actor, r.actions, r.approved, r.edited, r.rejected) for r in reviewers] == [
        ("fac-1", 3, 2, 1, 0),
        ("fac-2", 1, 0, 0, 1),
    ]
    assert (reviewers[0].active_hours, str(reviewers[0].per_active_hour)) == (2, "1.5")
    everything, _ = await review_stats(pool, Window.of(None, None, today))
    assert [(g.subject, g.pending, g.rate(g.approved)) for g in everything] == [
        ("Mathematics", 2, math.rate(math.approved)),
        ("Physics", 1, None),
    ]
    long_ago = datetime.date(2026, 1, 1)
    snapshot, nobody = await review_stats(pool, Window.of(long_ago, long_ago), "Mathematics")
    assert (snapshot, nobody) == (groups, [])  # the window bounds throughput, not the queue
