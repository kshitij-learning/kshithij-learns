"""Runs L1 (B20) on the B18 loop for one concept, or every locked concept under a node.

- **Gate:** the subject's manifest must be locked (409 `not_locked`), and only concepts in
  the locked manifest are built (doc 06's gate check, in code).
- **One loop run per concept**, at most CONCURRENT at a time, each staged as one
  `layer_l1` review item that decides the concept's L1 `layer_status` row.
- **Re-runs:** a concept waiting for review is skipped by the loop; an approved factsheet is
  skipped unless `regenerate` is set.
- **Approval** writes `concept_factsheets` with the evidence counted from SQL at that
  moment (S1), marks it faculty-approved, and records who approved it.
"""

import asyncio
import dataclasses
import datetime
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from kshitij.build.contract import Context, Contract, Target
from kshitij.build.loop import BuildLoop, Outcome
from kshitij.layers import l1
from kshitij.llm.gateway import Gateway
from kshitij.llm.ledger import Pool
from kshitij.review.model import Conn, Draft, Item, ReviewError, ReviewKind
from kshitij.review.queue import ReviewQueue

CONCURRENT = 4


class LayerError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code = status, code


@dataclass(frozen=True)
class ConceptRun:
    concept_id: str
    status: str  # staged | human | skipped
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


async def evidence(conn: Conn, concept_id: str) -> dict[str, Any]:
    """How the mapped papers test this concept, counted in SQL (S1): questions with it as the
    primary concept, as a supporting one only, by type and section, and sessions it
    appeared in (the L2 rows B15 writes)."""
    rows = await (
        await conn.execute(
            "SELECT q.primary_concept_id = %(c)s, q.question_type, coalesce(q.section, '') "
            "FROM questions q WHERE NOT q.fixture AND q.status IN ('approved', 'published') "
            "AND (q.primary_concept_id = %(c)s OR EXISTS (SELECT 1 FROM "
            "question_supporting_concepts s WHERE s.question_id = q.question_id "
            "AND s.concept_id = %(c)s))",
            {"c": concept_id},
        )
    ).fetchall()
    sessions = await (
        await conn.execute(
            "SELECT count(*) FILTER (WHERE appeared), count(*) "
            "FROM exam_overlay_yearly_frequency WHERE concept_id = %s",
            (concept_id,),
        )
    ).fetchone()
    primary = [r for r in rows if r[0]]
    by_section: dict[str, int] = {}
    for r in primary:
        by_section[r[2] or "unknown"] = by_section.get(r[2] or "unknown", 0) + 1
    return {
        "questions": len(primary),
        "supporting_only": len(rows) - len(primary),
        "mcq": sum(1 for r in primary if r[1] == "MCQ"),
        "numeric": sum(1 for r in primary if r[1] != "MCQ"),
        "by_section": by_section,
        "sessions_appeared": int(sessions[0]) if sessions else 0,
        "sessions_total": int(sessions[1]) if sessions else 0,
    }


class L1Builder:
    def __init__(self, pool: Pool, gateway: Gateway, queue: ReviewQueue) -> None:
        self.pool, self.gateway, self.queue = pool, gateway, queue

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

    async def _approved(self, concepts: list[str]) -> set[str]:
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT concept_id FROM concept_factsheets "
                    "WHERE faculty_approved AND concept_id = ANY(%s)",
                    (concepts,),
                )
            ).fetchall()
        return {str(r[0]) for r in rows}

    async def context(self, concept_id: str) -> tuple[Context, int]:
        """The prompt's variables for one concept, and how many past questions it has."""
        async with self.pool.connection() as conn:
            node = await (
                await conn.execute(
                    "SELECT c.name, c.subject, coalesce(c.typical_phrasing, '[]'::jsonb), "
                    "m.chapter, m.topic_group, "
                    "(SELECT name FROM concept_nodes WHERE concept_id = m.chapter), "
                    "(SELECT name FROM concept_nodes WHERE concept_id = m.topic_group), "
                    "(SELECT name FROM concept_nodes WHERE concept_id = c.parent_id) "
                    "FROM concept_nodes c JOIN node_manifest m USING (concept_id) "
                    "WHERE c.concept_id = %s",
                    (concept_id,),
                )
            ).fetchone()
            if node is None:
                raise LayerError(404, "not_found", f"{concept_id!r} is not in the manifest")
            sources = await (
                await conn.execute(
                    "SELECT source, line, text FROM concept_sources WHERE concept_id = %s "
                    "ORDER BY source DESC, line",
                    (concept_id,),
                )
            ).fetchall()
            questions = await (
                await conn.execute(
                    "SELECT question_id, paper_id, section, question_type, question_text, "
                    "correct_answer FROM questions WHERE primary_concept_id = %s "
                    "AND NOT fixture AND status IN ('approved', 'published') "
                    "ORDER BY paper_id DESC, order_in_paper LIMIT %s",
                    (concept_id, l1.MAX_QUESTIONS),
                )
            ).fetchall()
            blocks = []
            for n, q in enumerate(questions, 1):
                options = await (
                    await conn.execute(
                        "SELECT option_label, option_text, is_correct FROM question_options "
                        "WHERE question_id = %s ORDER BY option_label",
                        (q[0],),
                    )
                ).fetchall()
                blocks.append(l1.question_block(n, q, [(str(o[0]), str(o[1]), bool(o[2]))
                                                       for o in options]))  # fmt: skip
        name, subject, phrasing = str(node[0]), str(node[1]), list(node[2])
        path = " > ".join(str(p) for p in (node[5] or node[3], node[6] or node[4], node[7]) if p)
        syllabus = "\n".join(f"[{s[0]}.{s[1]}] {s[2]}" for s in sources) or "(no cited lines)"
        past = "\n\n".join(blocks) or "(no past-paper question is mapped to this concept yet)"
        variables = {
            "concept_id": concept_id,
            "concept_name": name,
            "subject": subject,
            "path": path,
            "syllabus": syllabus,
            "phrasings": "\n".join(f"- {p}" for p in phrasing) or "(none)",
            "questions": past,
        }
        shown = (
            f"{concept_id}: {name}\n{path}\n\nSyllabus lines:\n{syllabus}\n\n"
            f"Past-paper questions ({len(questions)}):\n\n{past}"
        )
        refs = (f"concept:{concept_id}", *(f"question:{q[0]}" for q in questions))
        source = {"kind": "text", "title": f"L1 sources for {concept_id}", "text": shown}
        return Context(variables, source, refs), len(questions)

    def contract(self, concept_id: str, context: Context) -> Contract:
        async def read(_: Target) -> Context:
            return context

        return Contract(
            name="layer_l1",
            task="layer_l1",
            version="v1",
            tier="reason",  # Gemini 3.8 Flash (doc 06 §2)
            schema=l1.Factsheet,
            entity_type=l1.ENTITY,
            review_kind=l1.KIND,
            context=read,
            rules=l1.rules_for(concept_id),
            description="B20: one concept's core factsheet",
        )

    async def generate(
        self, scope_id: str, cap: Decimal | None = None, regenerate: bool = False
    ) -> LayerRun:
        subject, concepts = await self.scope(scope_id)
        approved = set() if regenerate else await self._approved(concepts)
        run_id = f"layer:L1:{scope_id}:{datetime.datetime.now(datetime.UTC):%Y%m%dT%H%M%S}"
        gate = asyncio.Semaphore(CONCURRENT)

        async def one(concept_id: str) -> ConceptRun:
            if concept_id in approved:
                return ConceptRun(concept_id, "skipped", "approved")
            async with gate:
                context, questions = await self.context(concept_id)
                flags: tuple[dict[str, Any], ...] = ()
                if questions == 0:
                    flags = ({"code": "no_evidence", "field": "$", "message":
                              "no past-paper question is mapped to this concept; built from "
                              "the syllabus alone"},)  # fmt: skip
                loop = BuildLoop(self.gateway, self.gateway.ledger, Flagging(self.queue, flags))
                target = Target(concept_id, subject, concept_id, l1.LAYER, "node", concept_id)
                outcome = await loop.run(self.contract(concept_id, context), target, run_id, cap)
            reason = "pending review" if outcome.status == "skipped" else ""
            if outcome.status == "human":
                reason = "; ".join(v.text() for v in outcome.attempts[-1].violations)[:500]
            shown = flags if outcome.status != "skipped" else ()
            return ConceptRun(concept_id, outcome.status, reason, outcome.item_id, shown, outcome)

        runs = await asyncio.gather(*(one(c) for c in concepts))
        return LayerRun(l1.LAYER, scope_id, subject, list(runs))

    async def read(self, concept_id: str) -> dict[str, Any]:
        """The concept's L1 state, its approved factsheet if any, and its evidence now."""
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
                    (concept_id, l1.LAYER),
                )
            ).fetchone()
            pending = await (
                await conn.execute(
                    "SELECT item_id FROM review_items WHERE kind = %s AND entity_id = %s "
                    "AND state = 'pending' ORDER BY created_at DESC LIMIT 1",
                    (l1.KIND, concept_id),
                )
            ).fetchone()
            sheet = await (
                await conn.execute(
                    "SELECT definitions, formulae, no_formulae_reason, solution_path_tree, traps, "
                    "evidence, approved_by, approved_at, item_id FROM concept_factsheets "
                    "WHERE concept_id = %s AND faculty_approved",
                    (concept_id,),
                )
            ).fetchone()
            now = await evidence(conn, concept_id)
        factsheet = None
        if sheet is not None:
            factsheet = {
                "concept_id": concept_id,
                "definitions": sheet[0],
                "formulae": sheet[1],
                "no_formulae_reason": sheet[2] or "",
                "solution_path": sheet[3],
                "traps": sheet[4],
            }
        return {
            "concept_id": concept_id,
            "layer": l1.LAYER,
            "state": str(state[0]) if state else None,
            "pending_item_id": pending[0] if pending else None,
            "factsheet": factsheet,
            "evidence_at_approval": sheet[5] if sheet else None,
            "approved_by": sheet[6] if sheet else None,
            "approved_at": sheet[7] if sheet else None,
            "evidence": now,
        }


def validate(payload: dict[str, Any]) -> list[str]:
    """A faculty edit passes the same checks as the model's output (B18)."""
    try:
        data = l1.Factsheet.model_validate(payload).model_dump(mode="json")
    except ValueError as exc:
        return [" ".join(str(exc).split())]
    return [v.text() for rule in l1.rules_for(data["concept_id"]) for v in rule(data)]


async def apply_factsheet(conn: Conn, item: Item) -> None:
    if item.state == "rejected" or item.final is None:
        return
    sheet = l1.Factsheet.model_validate(item.final)
    if sheet.concept_id != item.entity_id:
        raise ReviewError(f"concept_id: must stay {item.entity_id!r}")
    found = await (
        await conn.execute(
            "SELECT 1 FROM node_manifest m JOIN manifest_locks l USING (subject) "
            "WHERE m.concept_id = %s",
            (sheet.concept_id,),
        )
    ).fetchone()
    if found is None:
        raise ReviewError(f"{sheet.concept_id} is not in a locked manifest")
    counted = await evidence(conn, sheet.concept_id)
    data = sheet.model_dump(mode="json")
    await conn.execute(
        "INSERT INTO concept_factsheets (concept_id, definitions, formulae, no_formulae_reason, "
        "solution_path_tree, traps, evidence, prompt_version, item_id, faculty_approved, "
        "approved_by, approved_at, updated_at) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, true, %s, now(), now()) "
        "ON CONFLICT (concept_id) DO UPDATE SET definitions = excluded.definitions, "
        "formulae = excluded.formulae, no_formulae_reason = excluded.no_formulae_reason, "
        "solution_path_tree = excluded.solution_path_tree, traps = excluded.traps, "
        "evidence = excluded.evidence, prompt_version = excluded.prompt_version, "
        "item_id = excluded.item_id, faculty_approved = true, "
        "approved_by = excluded.approved_by, approved_at = now(), updated_at = now()",
        (
            sheet.concept_id,
            json.dumps(data["definitions"]),
            json.dumps(data["formulae"]),
            sheet.no_formulae_reason or None,
            json.dumps(data["solution_path"]),
            json.dumps(data["traps"]),
            json.dumps(counted),
            "layer_l1/v1",
            item.item_id,
            item.decided_by,
        ),
    )


LAYER_KINDS = {l1.KIND: ReviewKind(l1.KIND, validate, apply_factsheet)}
