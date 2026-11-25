"""The engine against a real Postgres (B07): runs, vertical batching, the gate, two-pass order,
redelivery idempotency, leases, budget holds, retries, pause and resume, and the manifest."""

import asyncio
from collections.abc import AsyncIterator, Callable
from decimal import Decimal
from typing import Any
from uuid import UUID

import psycopg
import pytest
from psycopg_pool import AsyncConnectionPool

from kshitij.db import migrate
from kshitij.llm.ledger import Pool
from kshitij.llm.types import BudgetExceeded, ProviderError
from kshitij.orchestrator import engine as engine_module
from kshitij.orchestrator.dag import load_pipelines
from kshitij.orchestrator.engine import Engine, RunConflict, RunInvalid, UnknownRun
from kshitij.orchestrator.idempotency_store import PostgresIdempotencyStore
from kshitij.orchestrator.manifest import Manifest, ManifestError, ManifestNode
from kshitij.orchestrator.queues import LocalQueue
from kshitij.orchestrator.steps import StepContext, StepResult
from kshitij.resilience.idempotency import StoredResult

NODES = [("K1", "g1", 1), ("K2", "g1", 2), ("K3", "g2", 1)]


@pytest.fixture
async def pool(database_url: str) -> AsyncIterator[Pool]:
    migrate.main(["upgrade", "head"])
    with psycopg.connect(database_url, autocommit=True) as conn:
        for concept_id, _, _ in NODES:
            conn.execute(
                "INSERT INTO concept_nodes (concept_id, subject, level, name) "
                "VALUES (%s, 'Mathematics', 5, %s)",
                (concept_id, concept_id),
            )
    async with AsyncConnectionPool(database_url, min_size=1, max_size=6, open=False) as p:
        manifest = Manifest(p)
        for concept_id, group, position in NODES:
            await manifest.add(
                ManifestNode(concept_id, "Mathematics", "Functions", group, position)
            )
        await manifest.lock("Mathematics", "admin-1")
        yield p


Script = Callable[[StepContext], Any]


class Recorder:
    """Handlers that log each call, then follow a per-(step, entity) script."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []
        self.script: dict[tuple[str, str], Script] = {}

    def __call__(self, step: str) -> Any:
        async def handle(context: StepContext) -> StepResult:
            self.calls.append((context.step, context.entity_id))
            action = self.script.get((context.step, context.entity_id))
            outcome = action(context) if action else None
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome or StepResult("approved", {"attempt": context.attempt})

        return handle


def make(pool: Pool, pipeline: str = "dummy") -> tuple[Engine, LocalQueue, Recorder]:
    recorder = Recorder()
    pipelines = load_pipelines()
    queue = LocalQueue(background=False)
    engine = Engine(pool, pipelines, {s: recorder(s) for s in pipelines[pipeline].steps}, queue)
    queue.bind(engine.execute)
    return engine, queue, recorder


def rows(database_url: str, sql: str, *args: object) -> list[tuple[Any, ...]]:
    with psycopg.connect(database_url) as conn:
        return conn.execute(sql, args).fetchall()


async def step_id(pool: Pool, run_id: UUID, step: str, entity: str) -> UUID:
    async with pool.connection() as conn:
        row = await (
            await conn.execute(
                "SELECT step_id FROM pipeline_steps WHERE run_id = %s AND step = %s "
                "AND entity_id = %s",
                (run_id, step, entity),
            )
        ).fetchone()
    assert row is not None
    return UUID(str(row[0]))


# --- a whole run ---------------------------------------------------------------------------


async def test_a_run_finishes_one_topic_group_before_the_next(
    pool: Pool, database_url: str
) -> None:
    engine, queue, recorder = make(pool)

    run_id = await engine.create_run("dummy", "Mathematics", "ops-1")
    await queue.drain()

    assert await engine.run_state(run_id) == "succeeded"
    g1 = [i for i, (_, entity) in enumerate(recorder.calls) if entity in ("K1", "K2")]
    g2 = [i for i, (_, entity) in enumerate(recorder.calls) if entity == "K3"]
    assert max(g1) < min(g2)  # vertical batching
    for entity in ("K1", "K2", "K3"):
        steps = [s for s, e in recorder.calls if e == entity]
        assert steps == ["dummy_a", "dummy_b", "dummy_c"]
    assert rows(
        database_url,
        "SELECT count(*), count(*) FILTER (WHERE state = 'approved') FROM layer_status",
    ) == [(9, 9)]
    assert rows(database_url, "SELECT DISTINCT state, attempts FROM pipeline_steps") == [
        ("succeeded", 1)
    ]


async def test_a_staged_prerequisite_blocks_the_next_step_until_it_is_approved(
    pool: Pool, database_url: str
) -> None:
    engine, queue, recorder = make(pool)
    recorder.script[("dummy_b", "K2")] = lambda c: StepResult("staged", {})

    run_id = await engine.create_run("dummy", "Mathematics", "ops-1")
    await queue.drain()

    assert await engine.run_state(run_id) == "blocked"
    assert ("dummy_c", "K2") not in recorder.calls
    assert all(entity != "K3" for _, entity in recorder.calls)  # g2 waits for g1
    assert rows(
        database_url,
        "SELECT kind, entity_type, entity_id, outcome, inputs_ref, alternatives->>'step' "
        "FROM decision_log",
    ) == [("gate_block", "concept", "K2", "blocked", ["layer:dummy_b@node:K2"], "dummy_c")]

    await Manifest(pool).set_layer("node", "K2", "dummy_b", "approved", "faculty-1")
    await engine.resume(run_id)
    await queue.drain()

    assert await engine.run_state(run_id) == "succeeded"
    assert recorder.calls.count(("dummy_c", "K2")) == 1


async def test_the_layer_pipeline_runs_in_two_pass_order_with_a_subject_barrier(
    pool: Pool,
) -> None:
    engine, queue, recorder = make(pool, "layers")

    run_id = await engine.create_run("layers", "Mathematics", "ops-1")
    await queue.drain()

    assert await engine.run_state(run_id) == "succeeded"
    order = [step for step, _ in recorder.calls]
    lock = order.index("vocab_lock")
    assert order.count("vocab_lock") == 1
    assert max(i for i, s in enumerate(order) if s == "L9.core") < lock
    assert min(i for i, s in enumerate(order) if s == "L5") > lock
    for entity in ("K1", "K2", "K3"):
        mine = [s for s, e in recorder.calls if e == entity]
        assert mine.index("backlinks") > max(mine.index("L6L7"), mine.index("L8"))
        assert mine[-2:] == ["compile", "publish"]


async def test_the_subject_barrier_waits_for_every_node(pool: Pool, database_url: str) -> None:
    engine, queue, recorder = make(pool, "layers")
    recorder.script[("L9.core", "K3")] = lambda c: StepResult("staged", {})

    run_id = await engine.create_run("layers", "Mathematics", "ops-1")
    await queue.drain()

    assert await engine.run_state(run_id) == "blocked"
    assert "vocab_lock" not in [s for s, _ in recorder.calls]
    ((missing,),) = rows(
        database_url,
        "SELECT alternatives->'missing' FROM decision_log WHERE entity_id = 'Mathematics'",
    )
    assert missing == ["L9.core@node:K3"]


# --- redelivery and leases -----------------------------------------------------------------


async def test_a_redelivered_step_does_nothing(pool: Pool, database_url: str) -> None:
    engine, queue, recorder = make(pool)
    run_id = await engine.create_run("dummy", "Mathematics", "ops-1")
    await queue.drain()
    first = await step_id(pool, run_id, "dummy_a", "K1")

    again = await engine.execute(first)

    assert again == "succeeded"
    assert recorder.calls.count(("dummy_a", "K1")) == 1
    assert rows(database_url, "SELECT count(*) FROM pipeline_steps") == [(9,)]


async def test_two_deliveries_at_once_run_the_step_once(pool: Pool) -> None:
    engine, _queue, recorder = make(pool)
    run_id = await engine.create_run("dummy", "Mathematics", "ops-1")
    target = await step_id(pool, run_id, "dummy_a", "K1")

    states = await asyncio.gather(engine.execute(target), engine.execute(target))

    assert sorted(states) in (["running", "succeeded"], ["succeeded", "succeeded"])
    assert recorder.calls.count(("dummy_a", "K1")) == 1


async def test_a_step_whose_lease_expired_is_reclaimed(pool: Pool, database_url: str) -> None:
    engine, _queue, _recorder = make(pool)
    run_id = await engine.create_run("dummy", "Mathematics", "ops-1")
    target = await step_id(pool, run_id, "dummy_a", "K1")
    with psycopg.connect(database_url, autocommit=True) as conn:  # a worker died mid-step
        conn.execute(
            "UPDATE pipeline_steps SET state = 'running', attempts = 1, "
            "lease_until = now() - interval '1 minute' WHERE step_id = %s",
            (target,),
        )

    assert await engine.execute(target) == "succeeded"
    assert rows(database_url, "SELECT attempts FROM pipeline_steps WHERE step_id = %s", target) == [
        (2,)
    ]


async def test_unknown_steps_and_runs(pool: Pool) -> None:
    engine, _, _ = make(pool)

    with pytest.raises(UnknownRun):
        await engine.execute(UUID(int=1))
    with pytest.raises(UnknownRun):
        await engine.run_state(UUID(int=1))
    with pytest.raises(UnknownRun):
        await engine.pause(UUID(int=1))


# --- budget, retries, failures -------------------------------------------------------------


async def test_a_budget_refusal_holds_the_run_until_resumed_with_more(
    pool: Pool, database_url: str
) -> None:
    engine, queue, recorder = make(pool)
    refusals = [BudgetExceeded("run r", Decimal(1), Decimal(1))]
    recorder.script[("dummy_b", "K1")] = lambda c: refusals.pop() if refusals else None

    run_id = await engine.create_run("dummy", "Mathematics", "ops-1", run_cap_usd=Decimal(1))
    await queue.drain()

    assert await engine.run_state(run_id) == "budget_hold"
    assert rows(
        database_url, "SELECT state, attempts FROM pipeline_steps WHERE state = 'budget_hold'"
    ) == [("budget_hold", 0)]

    await engine.resume(run_id, run_cap_usd=Decimal(5))
    await queue.drain()

    assert await engine.run_state(run_id) == "succeeded"
    assert rows(database_url, "SELECT run_cap_usd FROM pipeline_runs") == [(Decimal(5),)]


@pytest.fixture
def no_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine_module, "backoff", lambda attempt: 0.0)


@pytest.mark.usefixtures("no_backoff")
async def test_retryable_failures_are_retried_then_fail_the_run(
    pool: Pool, database_url: str
) -> None:
    engine, queue, recorder = make(pool)
    outcomes = [ProviderError(503, True, "busy")] * 2
    recorder.script[("dummy_a", "K1")] = lambda c: outcomes.pop() if outcomes else None
    recorder.script[("dummy_a", "K2")] = lambda c: ProviderError(503, True, "still busy")

    run_id = await engine.create_run("dummy", "Mathematics", "ops-1")
    await queue.drain()

    assert await engine.run_state(run_id) == "failed"
    assert rows(
        database_url,
        "SELECT entity_id, state, attempts FROM pipeline_steps "
        "WHERE step = 'dummy_a' AND entity_id IN ('K1', 'K2') ORDER BY entity_id",
    ) == [("K1", "succeeded", 3), ("K2", "failed", 3)]

    recorder.script.pop(("dummy_a", "K2"))
    await engine.resume(run_id)
    await queue.drain()
    assert await engine.run_state(run_id) == "succeeded"


async def test_a_permanent_error_fails_at_once(pool: Pool, database_url: str) -> None:
    engine, queue, recorder = make(pool)
    recorder.script[("dummy_c", "K1")] = lambda c: ValueError("bad contract")

    run_id = await engine.create_run("dummy", "Mathematics", "ops-1")
    await queue.drain()

    assert await engine.run_state(run_id) == "failed"
    assert rows(database_url, "SELECT reason FROM pipeline_runs") == [("dummy_c on K1 failed",)]
    assert rows(
        database_url, "SELECT attempts, last_error FROM pipeline_steps WHERE state = 'failed'"
    ) == [(1, "ValueError: bad contract")]


def test_backoff_doubles_up_to_five_minutes() -> None:
    assert [engine_module.backoff(n) for n in (1, 2, 3, 10)] == [5.0, 10.0, 20.0, 300.0]


# --- pause and resume ----------------------------------------------------------------------


async def test_a_paused_run_runs_nothing_and_resume_requeues(pool: Pool) -> None:
    engine, queue, recorder = make(pool)
    run_id = await engine.create_run("dummy", "Mathematics", "ops-1")

    await engine.pause(run_id)
    await queue.drain()  # deliveries arrive but find the run paused
    assert recorder.calls == []
    assert await engine.run_state(run_id) == "paused"

    await engine.resume(run_id)
    await queue.drain()
    assert await engine.run_state(run_id) == "succeeded"
    assert len(recorder.calls) == 9


async def test_pause_and_resume_only_from_the_right_states(pool: Pool) -> None:
    engine, queue, _ = make(pool)
    run_id = await engine.create_run("dummy", "Mathematics", "ops-1")

    with pytest.raises(RunConflict, match="resume a run that is running"):
        await engine.resume(run_id)
    await queue.drain()
    with pytest.raises(RunConflict, match="pause a run that is succeeded"):
        await engine.pause(run_id)


# --- starting runs and the manifest --------------------------------------------------------


@pytest.mark.parametrize(
    ("pipeline", "subject", "chapter", "error"),
    [
        ("nothing", "Mathematics", None, "no pipeline"),
        ("dummy", "Physics", None, "not locked"),
        ("dummy", "Mathematics", "Vectors", "no manifest nodes"),
    ],
)
async def test_runs_that_cannot_start(
    pool: Pool, pipeline: str, subject: str, chapter: str | None, error: str
) -> None:
    engine, _, _ = make(pool)

    with pytest.raises(RunInvalid, match=error):
        await engine.create_run(pipeline, subject, "ops-1", chapter)


async def test_a_pipeline_without_handlers_cannot_start(pool: Pool) -> None:
    engine, _, _ = make(pool)  # dummy handlers only

    with pytest.raises(RunInvalid, match=r"no handler for L1\.core"):
        await engine.create_run("layers", "Mathematics", "ops-1")


async def test_a_locked_manifest_takes_no_new_nodes_and_locks_once(pool: Pool) -> None:
    manifest = Manifest(pool)

    with pytest.raises(ManifestError, match="locked"):
        await manifest.add(ManifestNode("K9", "Mathematics", "Functions", "g3", 1))
    with pytest.raises(ManifestError, match="no nodes"):
        await manifest.lock("Chemistry", "admin-1")
    again = await manifest.lock("Mathematics", "admin-2")
    assert (again.locked_by, again.nodes) == ("admin-1", 3)


async def test_manifest_pages_and_layers(pool: Pool) -> None:
    manifest = Manifest(pool)
    engine, queue, _ = make(pool)
    await engine.create_run("dummy", "Mathematics", "ops-1")
    await queue.drain()

    first, locks, cursor = await manifest.nodes("Mathematics", limit=2)
    rest, _, end = await manifest.nodes("Mathematics", limit=2, cursor=cursor)
    node, layers = await manifest.layers("K1")

    assert [n.concept_id for n in first + rest] == ["K1", "K2", "K3"]
    assert end is None
    assert locks["Mathematics"] is not None
    assert (node.topic_group, [layer.layer for layer in layers]) == (
        "g1",
        ["dummy_a", "dummy_b", "dummy_c"],
    )
    with pytest.raises(LookupError):
        await manifest.layers("K9")


async def test_the_postgres_idempotency_store_keeps_the_first_write(
    pool: Pool, database_url: str
) -> None:
    store = PostgresIdempotencyStore(pool)

    await store.put("k", StoredResult("f1", {"run": 1}))
    await store.put("k", StoredResult("f2", {"run": 2}))

    assert await store.get("k") == StoredResult("f1", {"run": 1})
    assert await store.get("other") is None
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute("UPDATE idempotency_keys SET expires_at = now() - interval '1 second'")
    assert await store.get("k") is None
    await store.put("k", StoredResult("f3", "new"))  # an expired key is replaced
    assert await store.get("k") == StoredResult("f3", "new")
