"""The workflow and gate engine (baseline §6.1, §7.3, §7.4; B07).

A run is planned in full when it starts: one step row per step per node (or per subject),
under the §7.4 unique key. Postgres, not a model, decides what runs next:

- `advance` finds the first unfinished unit (stage, topic group) and queues the steps in it
  whose same-node prerequisites have succeeded. One topic group finishes before the next
  starts (vertical batching); a subject-wide step waits for the whole subject.
- `execute` first claims the step in one UPDATE (queued, or running with an expired lease),
  so a redelivered task finds nothing to do. It then checks the gate: every prerequisite
  layer must be `approved` for that node, or the step is `blocked` and a `gate_block`
  decision names what is missing. The engine raises; it never warns (doc 02 §4.0).
- A budget refusal puts the step and the run in `budget_hold`; a retryable failure is tried
  again after a backoff, up to MAX_ATTEMPTS; anything else fails the step and the run.
- `resume` puts blocked, held and failed steps back to pending and re-queues what was queued.
"""

import datetime
import json
import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from kshitij.llm.ledger import Decision, Pool, record_decision
from kshitij.llm.types import BudgetExceeded, ProviderError
from kshitij.orchestrator.dag import Pipeline
from kshitij.orchestrator.queues import Delivery, Queue
from kshitij.orchestrator.steps import Handler, StepContext
from kshitij.resilience import BulkheadFull, CircuitOpen, TimedOut

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 3
LEASE = datetime.timedelta(minutes=15)
RESUMABLE = ("paused", "blocked", "budget_hold", "failed")


class RunInvalid(ValueError):
    """A run that cannot start: unknown pipeline, no handler, unlocked or empty manifest."""


class RunConflict(ValueError):
    """The run is not in a state that allows this action."""


class UnknownRun(LookupError):
    pass


def backoff(attempt: int) -> float:
    return float(min(300, 5 * 2 ** (attempt - 1)))


def retryable(exc: Exception) -> bool:
    if isinstance(exc, ProviderError):
        return exc.retryable
    return isinstance(exc, (TimedOut, CircuitOpen, BulkheadFull))


@dataclass(frozen=True)
class _Claimed:
    step_id: UUID
    run_id: UUID
    step: str
    scope: str
    entity_id: str
    attempt: int
    prompt_version: str
    pipeline: str
    subject: str
    run_cap_usd: Decimal | None


class Engine:
    def __init__(
        self,
        pool: Pool,
        pipelines: dict[str, Pipeline],
        handlers: dict[str, Handler],
        queue: Queue,
    ) -> None:
        self.pool = pool
        self.pipelines = pipelines
        self.handlers = handlers
        self.queue = queue

    # --- starting a run ------------------------------------------------------------------

    async def create_run(
        self,
        pipeline: str,
        subject: str,
        started_by: str,
        chapter: str | None = None,
        run_cap_usd: Decimal | None = None,
    ) -> UUID:
        spec = self.pipelines.get(pipeline)
        if spec is None:
            raise RunInvalid(f"no pipeline {pipeline!r}")
        missing = sorted(step for step in spec.steps if step not in self.handlers)
        if missing:
            raise RunInvalid(f"pipeline {pipeline} has no handler for {', '.join(missing)}")
        async with self.pool.connection() as conn, conn.transaction():
            locked = await (
                await conn.execute("SELECT 1 FROM manifest_locks WHERE subject = %s", (subject,))
            ).fetchone()
            if locked is None:
                raise RunInvalid(f"the manifest for {subject} is not locked")
            nodes = await (
                await conn.execute(
                    "SELECT concept_id, topic_group FROM node_manifest WHERE subject = %s "
                    "AND (%s::text IS NULL OR chapter = %s) "
                    "ORDER BY topic_group, position, concept_id",
                    (subject, chapter, chapter),
                )
            ).fetchall()
            if not nodes:
                raise RunInvalid(f"no manifest nodes for {subject} {chapter or ''}".strip())
            run = await (
                await conn.execute(
                    "INSERT INTO pipeline_runs (pipeline, subject, chapter, state, run_cap_usd, "
                    "started_by) VALUES (%s, %s, %s, 'running', %s, %s) RETURNING run_id",
                    (pipeline, subject, chapter, run_cap_usd, started_by),
                )
            ).fetchone()
            assert run is not None  # noqa: S101 - INSERT ... RETURNING always returns
            run_id: UUID = run[0]
            rows: list[tuple[int, str, str, str, str]] = []
            for stage in spec.stages:
                if stage.scope == "subject":
                    rows.extend(
                        (stage.index, "*", "subject", subject, step) for step in stage.steps
                    )
                    continue
                for concept_id, group in nodes:
                    rows.extend((stage.index, group, "node", concept_id, s) for s in stage.steps)
            async with conn.cursor() as cur:
                await cur.executemany(
                    "INSERT INTO pipeline_steps (run_id, step, stage, topic_group, scope_type, "
                    "entity_id, prompt_version, queue, state) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'pending')",
                    [
                        (
                            run_id,
                            step,
                            stage,
                            group,
                            scope,
                            entity,
                            spec.steps[step].prompt_version,
                            spec.steps[step].queue,
                        )
                        for stage, group, scope, entity, step in rows
                    ],
                )
        await self.advance(run_id)
        return run_id

    # --- what runs next ------------------------------------------------------------------

    async def advance(self, run_id: UUID) -> None:
        deliveries: list[Delivery] = []
        async with self.pool.connection() as conn, conn.transaction():
            run = await (
                await conn.execute(
                    "SELECT pipeline, state FROM pipeline_runs WHERE run_id = %s FOR UPDATE",
                    (run_id,),
                )
            ).fetchone()
            if run is None or run[1] != "running":
                return
            spec = self.pipelines[run[0]]
            unit = await (
                await conn.execute(
                    "SELECT stage, topic_group FROM pipeline_steps "
                    "WHERE run_id = %s AND state <> 'succeeded' "
                    "ORDER BY stage, topic_group LIMIT 1",
                    (run_id,),
                )
            ).fetchone()
            if unit is None:
                await self._set_run(conn, run_id, "succeeded")
                return
            steps = await (
                await conn.execute(
                    "SELECT step_id, step, entity_id, state, queue, attempts, generation "
                    "FROM pipeline_steps WHERE run_id = %s AND stage = %s AND topic_group = %s",
                    (run_id, unit[0], unit[1]),
                )
            ).fetchall()
            done = {(s[1], s[2]) for s in steps if s[3] == "succeeded"}
            stage = spec.stages[unit[0]].steps
            ready = [
                s
                for s in steps
                if s[3] == "pending"
                and all((p, s[2]) in done for p in spec.steps[s[1]].after if p in stage)
            ]
            for step_id, _, _, _, queue, attempts, generation in ready:
                await conn.execute(
                    "UPDATE pipeline_steps SET state = 'queued', updated_at = now() "
                    "WHERE step_id = %s AND state = 'pending'",
                    (step_id,),
                )
                deliveries.append(Delivery(step_id, queue, attempts + 1, generation))
            active = any(s[3] in ("queued", "running") for s in steps) or ready
            if not active and any(s[3] == "blocked" for s in steps):
                await self._set_run(conn, run_id, "blocked", "a step is blocked at the gate")
        for delivery in deliveries:
            await self.queue.enqueue(delivery)

    # --- executing one step --------------------------------------------------------------

    async def execute(self, step_id: UUID) -> str:
        """Run one step if it can be claimed; returns the step's state afterwards."""
        claimed = await self._claim(step_id)
        if claimed is None:
            return await self.step_state(step_id)
        missing = await self._missing(claimed)
        if missing:
            await self._blocked(claimed, missing)
            await self.advance(claimed.run_id)
            return "blocked"
        context = StepContext(
            claimed.run_id,
            claimed.step,
            "subject" if claimed.scope == "subject" else "node",
            claimed.entity_id,
            claimed.subject,
            claimed.attempt,
            claimed.prompt_version,
            claimed.run_cap_usd,
        )
        try:
            result = await self.handlers[claimed.step](context)
        except BudgetExceeded as exc:
            return await self._hold(claimed, exc)
        except Exception as exc:
            return await self._failed(claimed, exc)
        async with self.pool.connection() as conn, conn.transaction():
            await conn.execute(
                "UPDATE pipeline_steps SET state = 'succeeded', output = %s, lease_until = NULL, "
                "last_error = NULL, updated_at = now() WHERE step_id = %s",
                (json.dumps(result.output, default=str), step_id),
            )
            await conn.execute(
                "INSERT INTO layer_status (scope_type, scope_id, layer, state, run_id, "
                "updated_by) VALUES (%s, %s, %s, %s, %s, 'pipeline') "
                "ON CONFLICT (scope_type, scope_id, layer) DO UPDATE SET state = "
                "EXCLUDED.state, run_id = EXCLUDED.run_id, updated_by = EXCLUDED.updated_by, "
                "updated_at = now()",
                (
                    claimed.scope,
                    claimed.entity_id,
                    claimed.step,
                    result.layer_state,
                    claimed.run_id,
                ),
            )
        await self.advance(claimed.run_id)
        return "succeeded"

    async def _claim(self, step_id: UUID) -> _Claimed | None:
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute(
                    "UPDATE pipeline_steps s SET state = 'running', attempts = s.attempts + 1, "
                    "lease_until = now() + %s, updated_at = now() FROM pipeline_runs r "
                    "WHERE s.step_id = %s AND r.run_id = s.run_id AND r.state = 'running' "
                    "AND ((s.state = 'queued' AND (s.not_before IS NULL OR s.not_before <= now())) "
                    "     OR (s.state = 'running' AND s.lease_until < now())) "
                    "RETURNING s.step_id, s.run_id, s.step, s.scope_type, s.entity_id, "
                    "s.attempts, s.prompt_version, r.pipeline, r.subject, r.run_cap_usd",
                    (LEASE, step_id),
                )
            ).fetchone()
        return _Claimed(*row) if row else None

    async def _missing(self, claimed: _Claimed) -> list[str]:
        """Prerequisite layers not approved for this node (or, for a subject-wide step, for
        every node of the subject)."""
        spec = self.pipelines[claimed.pipeline].steps
        missing: list[str] = []
        async with self.pool.connection() as conn:
            for prerequisite in spec[claimed.step].after:
                if spec[prerequisite].scope == "subject":
                    scope, ids = "subject", [claimed.subject]
                elif claimed.scope == "node":
                    scope, ids = "node", [claimed.entity_id]
                else:
                    rows = await (
                        await conn.execute(
                            "SELECT concept_id FROM node_manifest WHERE subject = %s",
                            (claimed.subject,),
                        )
                    ).fetchall()
                    scope, ids = "node", [r[0] for r in rows]
                approved = await (
                    await conn.execute(
                        "SELECT scope_id FROM layer_status WHERE scope_type = %s AND layer = %s "
                        "AND state = 'approved' AND scope_id = ANY(%s)",
                        (scope, prerequisite, ids),
                    )
                ).fetchall()
                lacking = sorted(set(ids) - {r[0] for r in approved})
                missing.extend(f"{prerequisite}@{scope}:{i}" for i in lacking)
        return missing

    async def _blocked(self, claimed: _Claimed, missing: list[str]) -> None:
        reason = f"{claimed.step} needs approved: {', '.join(missing[:20])}"
        async with self.pool.connection() as conn:
            await conn.execute(
                "UPDATE pipeline_steps SET state = 'blocked', attempts = attempts - 1, "
                "lease_until = NULL, last_error = %s, updated_at = now() WHERE step_id = %s",
                (reason, claimed.step_id),
            )
        await record_decision(
            self.pool,
            Decision(
                kind="gate_block",
                entity_type="concept" if claimed.scope == "node" else "subject",
                entity_id=claimed.entity_id,
                outcome="blocked",
                reason=reason,
                alternatives={
                    "run_id": str(claimed.run_id),
                    "step": claimed.step,
                    "missing": missing,
                },
                inputs_ref=tuple(
                    f"layer:{m.split('@')[0]}@{m.split('@')[1]}" for m in missing[:50]
                ),
                prompt_version=claimed.prompt_version or None,
            ),
        )

    async def _hold(self, claimed: _Claimed, exc: BudgetExceeded) -> str:
        async with self.pool.connection() as conn, conn.transaction():
            await conn.execute(
                "UPDATE pipeline_steps SET state = 'budget_hold', attempts = attempts - 1, "
                "lease_until = NULL, last_error = %s, updated_at = now() WHERE step_id = %s",
                (str(exc), claimed.step_id),
            )
            await self._set_run(conn, claimed.run_id, "budget_hold", str(exc), only_running=True)
        return "budget_hold"

    async def _failed(self, claimed: _Claimed, exc: Exception) -> str:
        if retryable(exc) and claimed.attempt < MAX_ATTEMPTS:
            delay = backoff(claimed.attempt)
            async with self.pool.connection() as conn:
                row = await (
                    await conn.execute(
                        "UPDATE pipeline_steps SET state = 'queued', lease_until = NULL, "
                        "last_error = %s, not_before = now() + %s, updated_at = now() "
                        "WHERE step_id = %s RETURNING queue, generation",
                        (str(exc), datetime.timedelta(seconds=delay), claimed.step_id),
                    )
                ).fetchone()
            assert row is not None  # noqa: S101 - the step was just claimed
            await self.queue.enqueue(
                Delivery(claimed.step_id, row[0], claimed.attempt + 1, row[1], delay)
            )
            return "queued"
        log.warning("step %s %s failed: %s", claimed.step, claimed.entity_id, exc)
        async with self.pool.connection() as conn, conn.transaction():
            await conn.execute(
                "UPDATE pipeline_steps SET state = 'failed', lease_until = NULL, last_error = %s, "
                "updated_at = now() WHERE step_id = %s",
                (f"{type(exc).__name__}: {exc}", claimed.step_id),
            )
            await self._set_run(
                conn, claimed.run_id, "failed", f"{claimed.step} on {claimed.entity_id} failed"
            )
        return "failed"

    # --- operator actions ----------------------------------------------------------------

    async def pause(self, run_id: UUID) -> None:
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute(
                    "UPDATE pipeline_runs SET state = 'paused', reason = 'paused by an operator', "
                    "updated_at = now() WHERE run_id = %s AND state IN ('running', 'blocked') "
                    "RETURNING run_id",
                    (run_id,),
                )
            ).fetchone()
        if row is None:
            raise await self._conflict(run_id, "pause")

    async def resume(self, run_id: UUID, run_cap_usd: Decimal | None = None) -> None:
        """Re-check blocked steps, release budget holds (with a new cap, if given), give
        failed steps fresh attempts, and re-queue steps that were waiting."""
        deliveries = []
        async with self.pool.connection() as conn, conn.transaction():
            row = await (
                await conn.execute(
                    "UPDATE pipeline_runs SET state = 'running', reason = NULL, "
                    "run_cap_usd = coalesce(%s, run_cap_usd), updated_at = now() "
                    "WHERE run_id = %s AND state = ANY(%s) RETURNING run_id",
                    (run_cap_usd, run_id, list(RESUMABLE)),
                )
            ).fetchone()
            if row is None:
                raise await self._conflict(run_id, "resume")
            await conn.execute(
                "UPDATE pipeline_steps SET state = 'pending', last_error = NULL, "
                "not_before = NULL, "
                "attempts = CASE WHEN state = 'failed' THEN 0 ELSE attempts END, "
                # a fresh task name: the queue drops a name it has seen (as Cloud Tasks does)
                "generation = generation + 1, "
                "updated_at = now() WHERE run_id = %s "
                "AND state IN ('blocked', 'budget_hold', 'failed')",
                (run_id,),
            )
            queued = await (
                await conn.execute(
                    "UPDATE pipeline_steps SET generation = generation + 1, not_before = NULL, "
                    "updated_at = now() WHERE run_id = %s AND state = 'queued' "
                    "RETURNING step_id, queue, attempts, generation",
                    (run_id,),
                )
            ).fetchall()
            deliveries = [Delivery(s, q, a + 1, g) for s, q, a, g in queued]
        for delivery in deliveries:
            await self.queue.enqueue(delivery)
        await self.advance(run_id)

    async def _conflict(self, run_id: UUID, action: str) -> Exception:
        state = await self.run_state(run_id)
        return RunConflict(f"cannot {action} a run that is {state}")

    # --- reading -------------------------------------------------------------------------

    async def run_state(self, run_id: UUID) -> str:
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute("SELECT state FROM pipeline_runs WHERE run_id = %s", (run_id,))
            ).fetchone()
        if row is None:
            raise UnknownRun(f"no run {run_id}")
        return str(row[0])

    async def step_state(self, step_id: UUID) -> str:
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute(
                    "SELECT state FROM pipeline_steps WHERE step_id = %s", (step_id,)
                )
            ).fetchone()
        if row is None:
            raise UnknownRun(f"no step {step_id}")
        return str(row[0])

    async def _set_run(
        self,
        conn: Any,
        run_id: UUID,
        state: str,
        reason: str | None = None,
        only_running: bool = False,
    ) -> None:
        await conn.execute(
            "UPDATE pipeline_runs SET state = %s, reason = %s, updated_at = now() "
            "WHERE run_id = %s AND (NOT %s OR state = 'running')",
            (state, reason, run_id, only_running),
        )
