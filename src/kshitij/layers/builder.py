"""Runs one layer (B20 L1; B21 L2, L3, L4; B22 L9 core; B23 L5) on the B18 loop for one concept, or
every locked concept under a node.

- **Gate:** the subject's manifest must be locked (409 `not_locked`), and only concepts in
  the locked manifest are built (doc 06's gate check, in code). A concept whose previous
  layer (§6.1: L1 -> L2 -> L3 -> L4 -> L9 core -> L5) is not approved is `blocked`, with no call.
- **One loop run per concept**, at most CONCURRENT at a time, each staged as one review item
  of the layer's kind that decides the concept's `layer_status` row. A concept the spec says
  to stage as it is (no evidence to build from) is staged without a model call, flagged.
- **Re-runs:** a concept waiting for review is skipped; an approved one is skipped unless
  `regenerate` is set.
- **Approval** is the spec's: it writes the layer's table with counts from SQL (S1) and
  records who approved it.
"""

import asyncio
import dataclasses
import datetime
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from kshitij.build.contract import Context, Contract, Target, Verify
from kshitij.build.loop import BY, BuildLoop, Outcome
from kshitij.layers import l8
from kshitij.layers.base import flag
from kshitij.layers.specs import LAYER_KINDS, SPECS, LayerError, Prepared, Spec, evidence
from kshitij.layers.verify import Checking, Verifier
from kshitij.llm.gateway import Gateway
from kshitij.llm.ledger import Pool
from kshitij.review.model import Draft
from kshitij.review.queue import ReviewQueue

__all__ = ["LAYER_KINDS", "SPECS", "LayerBuilder", "LayerError", "LayerRun"]
CONCURRENT = 4
REVISABLE = ("L5",)  # whose records stage back as their own payload


@dataclass(frozen=True)
class ConceptRun:
    concept_id: str
    status: str  # staged | human | skipped | blocked
    reason: str = ""
    item_id: UUID | None = None
    flags: tuple[dict[str, Any], ...] = ()
    outcome: Outcome | None = None

    @property
    def cost_usd(self) -> Decimal:
        return self.outcome.cost_usd if self.outcome else Decimal(0)


@dataclass(frozen=True)
class LayerRun:
    layer: str
    scope_id: str
    subject: str
    concepts: list[ConceptRun]

    @property
    def cost_usd(self) -> Decimal:
        return sum((c.cost_usd for c in self.concepts), Decimal(0))


class Flagging:
    """Stands in for the review queue inside the loop and adds this run's own flags (such
    as `no_evidence`) to whatever the loop stages."""

    def __init__(self, queue: ReviewQueue, flags: tuple[dict[str, Any], ...]) -> None:
        self.queue, self.flags = queue, flags

    async def pending(self, kind: str, entity_type: str, entity_id: str) -> bool:
        return await self.queue.pending(kind, entity_type, entity_id)

    async def submit(self, draft: Draft) -> UUID:
        return await self.queue.submit(dataclasses.replace(draft, flags=draft.flags + self.flags))


class LayerBuilder:
    def __init__(self, pool: Pool, gateway: Gateway, queue: ReviewQueue) -> None:
        self.pool, self.gateway, self.queue = pool, gateway, queue
        self.verifier = Verifier(gateway)  # one per app: its gate bounds every L8 run (§6.4)

    @staticmethod
    def spec(layer: str) -> Spec:
        if layer not in SPECS:
            raise LayerError(404, "not_found", f"no layer {layer!r}")
        return SPECS[layer]

    async def scope(self, scope_id: str) -> tuple[str, list[str]]:
        """The scope node's subject and the locked concepts at or under it, in manifest
        order."""
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute(
                    "SELECT subject FROM concept_nodes WHERE concept_id = %s AND NOT fixture",
                    (scope_id,),
                )
            ).fetchone()
            if row is None:
                raise LayerError(404, "not_found", f"no concept node {scope_id!r}")
            subject = str(row[0])
            lock = await (
                await conn.execute("SELECT 1 FROM manifest_locks WHERE subject = %s", (subject,))
            ).fetchone()
            if lock is None:
                raise LayerError(409, "not_locked", f"the {subject} manifest is not locked")
            found = await (
                await conn.execute(
                    "WITH RECURSIVE under AS (SELECT concept_id FROM concept_nodes "
                    "WHERE concept_id = %s UNION SELECT c.concept_id FROM concept_nodes c "
                    "JOIN under u ON c.parent_id = u.concept_id) "
                    "SELECT m.concept_id FROM node_manifest m JOIN under USING (concept_id) "
                    "ORDER BY m.chapter, m.topic_group, m.position, m.concept_id",
                    (scope_id,),
                )
            ).fetchall()
        concepts = [str(r[0]) for r in found]
        if not concepts:
            raise LayerError(422, "no_concepts", f"no locked concept at or under {scope_id!r}")
        return subject, concepts

    async def approved(self, spec: Spec, concepts: list[str]) -> set[str]:
        async with self.pool.connection() as conn:
            rows = await (await conn.execute(spec.approved_sql, (concepts,))).fetchall()
        return {str(r[0]) for r in rows}

    def contract(
        self, spec: Spec, prepared: Prepared, verify: Verify | None = None, fresh: bool = False
    ) -> Contract:
        async def read(_: Target) -> Context:
            return prepared.context

        return Contract(
            name=spec.kind,
            task=spec.kind,
            version=spec.version,
            tier=spec.tier,
            schema=spec.schema,
            entity_type=spec.entity,
            review_kind=spec.kind,
            context=read,
            rules=prepared.rules,
            timeout_seconds=spec.timeout_seconds,
            verify=verify,
            fresh=fresh,
            description=f"{spec.layer}: one concept's {spec.entity.replace('_', ' ')}",
        )

    async def _stage(self, spec: Spec, subject: str, concept_id: str, p: Prepared) -> ConceptRun:
        """Stage a payload as it is, with no model call (nothing to build it from)."""
        if await self.queue.pending(spec.kind, spec.entity, concept_id):
            return ConceptRun(concept_id, "skipped", "pending review")
        assert p.direct is not None  # noqa: S101 - only called for a direct payload
        item = await self.queue.submit(
            Draft(
                kind=spec.kind,
                subject=subject,
                entity_type=spec.entity,
                entity_id=concept_id,
                payload=p.direct,
                submitted_by=BY,
                layer=spec.layer,
                scope_type="node",
                scope_id=concept_id,
                concept_id=concept_id,
                source_ref=p.context.source_ref,
                flags=p.flags,
            )
        )
        return ConceptRun(concept_id, "staged", "", item, p.flags)

    async def generate(
        self,
        layer: str,
        scope_id: str,
        cap: Decimal | None = None,
        regenerate: bool = False,
        fresh: bool = False,
    ) -> LayerRun:
        spec = self.spec(layer)
        subject, concepts = await self.scope(scope_id)
        done = set() if regenerate else await self.approved(spec, concepts)
        before = SPECS[spec.after] if spec.after else None
        ready = set(concepts) if before is None else await self.approved(before, concepts)
        stamp = f"{datetime.datetime.now(datetime.UTC):%Y%m%dT%H%M%S}"
        run_id = f"layer:{spec.layer}:{scope_id}:{stamp}"
        gate = asyncio.Semaphore(CONCURRENT)

        async def one(concept_id: str) -> ConceptRun:
            if concept_id in done:
                return ConceptRun(concept_id, "skipped", "approved")
            if concept_id not in ready:
                return ConceptRun(concept_id, "blocked", f"{spec.after} is not approved")
            async with gate:
                async with self.pool.connection() as conn:
                    prepared = await spec.prepare(conn, concept_id)
                if prepared.direct is not None:
                    return await self._stage(spec, subject, concept_id, prepared)
                stager: Flagging | Checking = Flagging(self.queue, prepared.flags)
                if spec.layer == l8.LAYER:  # every probe's key is solved before staging
                    stager = Checking(
                        self.queue,
                        self.verifier,
                        self.pool,
                        prepared.flags,
                        run_id,
                        cap,
                        concept_id,
                    )
                loop = BuildLoop(self.gateway, self.gateway.ledger, stager)
                target = Target(concept_id, subject, concept_id, spec.layer, "node", concept_id)
                verify = stager.verify if isinstance(stager, Checking) else None
                contract = self.contract(spec, prepared, verify, fresh)
                outcome = await loop.run(contract, target, run_id, cap)
            reason = "pending review" if outcome.status == "skipped" else ""
            if outcome.status == "human":
                reason = "; ".join(v.text() for v in outcome.attempts[-1].violations)[:500]
            found = stager.found if isinstance(stager, Checking) else ()
            shown = prepared.flags + found if outcome.status != "skipped" else ()
            return ConceptRun(concept_id, outcome.status, reason, outcome.item_id, shown, outcome)

        try:  # a TaskGroup: one concept's outage cancels the others, none left running (B24)
            async with asyncio.TaskGroup() as group:
                tasks = [group.create_task(one(c)) for c in concepts]
        except BaseExceptionGroup as failed:
            first: BaseException = failed
            while isinstance(first, BaseExceptionGroup):
                first = first.exceptions[0]
            raise first from failed
        runs = [t.result() for t in tasks]
        return LayerRun(spec.layer, scope_id, subject, list(runs))

    async def revise(self, layer: str, concept_id: str, by: str) -> LayerRun:
        """Stage the concept's approved record again, as it is and with no model call, so
        faculty can correct its text (v0.50: L5 only). Approval rewrites it in place, keeping
        each misconception's id, so the cards, probes and matches that use them stay valid."""
        if layer not in REVISABLE:
            raise LayerError(422, "not_revisable", f"only {', '.join(REVISABLE)} can be revised")
        spec = self.spec(layer)
        subject, concepts = await self.scope(concept_id)
        if concepts != [concept_id]:
            raise LayerError(422, "not_a_concept", f"{concept_id!r} is not a single concept")
        async with self.pool.connection() as conn:
            record = await spec.record(conn, concept_id)
        if record is None:
            raise LayerError(409, "not_approved", f"{concept_id} has no approved {layer} to revise")
        content = record["content"]
        payload = {
            **content,
            "misconceptions": [
                {k: v for k, v in m.items() if k != "misconception_id"}
                for m in content["misconceptions"]
            ],
        }
        note = flag("revise", f"the approved {layer}, staged unchanged by {by} to correct")
        run = await self._stage(
            spec, subject, concept_id, Prepared(Context({}), (), (note,), payload)
        )
        if run.status == "skipped":
            raise LayerError(409, "pending", f"{concept_id} already has a {layer} item to review")
        return LayerRun(spec.layer, concept_id, subject, [run])

    async def read(self, layer: str, concept_id: str) -> dict[str, Any]:
        """The concept's state in a layer, its pending item, its approved record if any, and
        its evidence counted now."""
        spec = self.spec(layer)
        async with self.pool.connection() as conn:
            node = await (
                await conn.execute(
                    "SELECT 1 FROM node_manifest WHERE concept_id = %s", (concept_id,)
                )
            ).fetchone()
            if node is None:
                raise LayerError(404, "not_found", f"{concept_id!r} is not in the manifest")
            state = await (
                await conn.execute(
                    "SELECT state FROM layer_status WHERE scope_type = 'node' AND scope_id = %s "
                    "AND layer = %s",
                    (concept_id, spec.layer),
                )
            ).fetchone()
            pending = await (
                await conn.execute(
                    "SELECT item_id FROM review_items WHERE kind = %s AND entity_id = %s "
                    "AND state = 'pending' ORDER BY created_at DESC LIMIT 1",
                    (spec.kind, concept_id),
                )
            ).fetchone()
            record = await spec.record(conn, concept_id)
            now = await evidence(conn, concept_id)
        return {
            "concept_id": concept_id,
            "layer": spec.layer,
            "state": str(state[0]) if state else None,
            "pending_item_id": pending[0] if pending else None,
            "record": record["content"] if record else None,
            "factsheet": record["content"] if record and spec.layer == "L1" else None,
            "evidence_at_approval": record["evidence"] if record else None,
            "approved_by": record["approved_by"] if record else None,
            "approved_at": record["approved_at"] if record else None,
            "evidence": now,
        }
