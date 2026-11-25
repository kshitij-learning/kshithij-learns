"""B07 exit demo: the dummy a → b → c DAG over three nodes in two topic groups runs, blocks
at the gate, holds on budget, resumes, and ignores a redelivered task. Engine and Postgres
are the real ones; the step handlers are scripted so each situation can be shown."""

import asyncio
import os
from decimal import Decimal

from psycopg_pool import AsyncConnectionPool

from kshitij.llm.types import BudgetExceeded
from kshitij.orchestrator.dag import load_pipelines
from kshitij.orchestrator.engine import Engine
from kshitij.orchestrator.manifest import Manifest
from kshitij.orchestrator.queues import LocalQueue
from kshitij.orchestrator.steps import StepContext, StepResult

calls: list[str] = []
script: dict[tuple[str, str], object] = {}


async def handler(context: StepContext) -> StepResult:
    calls.append(f"{context.step}:{context.entity_id}")
    outcome = script.pop((context.step, context.entity_id), None)
    if isinstance(outcome, BaseException):
        raise outcome
    return outcome if isinstance(outcome, StepResult) else StepResult("approved")


async def show(pool: AsyncConnectionPool, engine: Engine, run_id: object, label: str) -> None:
    async with pool.connection() as conn:
        counts = await (
            await conn.execute(
                "SELECT state, count(*) FROM pipeline_steps WHERE run_id = %s GROUP BY 1 "
                "ORDER BY 1",
                (run_id,),
            )
        ).fetchall()
    print(f"{label}: run {await engine.run_state(run_id)}; steps {dict(counts)}")


async def main() -> None:
    async with AsyncConnectionPool(os.environ["DATABASE_URL"], open=False) as pool:
        queue = LocalQueue(background=False)
        engine = Engine(
            pool, load_pipelines(), {s: handler for s in ("dummy_a", "dummy_b", "dummy_c")}, queue
        )
        queue.bind(engine.execute)

        print("1. Gate block: dummy_b on K2 comes back staged (awaiting review)")
        script[("dummy_b", "K2")] = StepResult("staged")
        run = await engine.create_run("dummy", "Mathematics", "demo-ops")
        await queue.drain()
        print("   order so far:", " ".join(calls))
        await show(pool, engine, run, "   after drain")
        async with pool.connection() as conn:
            decision = await (
                await conn.execute(
                    "SELECT kind, entity_id, reason FROM decision_log "
                    "ORDER BY created_at DESC LIMIT 1"
                )
            ).fetchone()
        print("   decision:", decision)

        print("2. Faculty approves dummy_b on K2; the run is resumed")
        await Manifest(pool).set_layer("node", "K2", "dummy_b", "approved", "demo-faculty")
        await engine.resume(run)
        await queue.drain()
        await show(pool, engine, run, "   after resume")
        print("   K3 (group g2) ran only after group g1 finished:", " ".join(calls[-3:]))

        print("3. Budget hold: dummy_a on K3 is refused by the budget guard")
        calls.clear()
        script[("dummy_a", "K3")] = BudgetExceeded("run demo", Decimal("0.01"), Decimal("0.01"))
        run2 = await engine.create_run(
            "dummy", "Mathematics", "demo-ops", run_cap_usd=Decimal("0.01")
        )
        await queue.drain()
        await show(pool, engine, run2, "   after drain")
        await engine.resume(run2, run_cap_usd=Decimal("1"))
        await queue.drain()
        await show(pool, engine, run2, "   after resume with a $1 cap")

        print("4. Redelivery: a finished step's task arrives again")
        async with pool.connection() as conn:
            row = await (
                await conn.execute(
                    "SELECT step_id FROM pipeline_steps WHERE run_id = %s AND step = 'dummy_a' "
                    "AND entity_id = 'K1'",
                    (run2,),
                )
            ).fetchone()
        before = len(calls)
        state = await engine.execute(row[0])
        print(f"   execute again -> {state}; handler calls added: {len(calls) - before}")


asyncio.run(main())
