"""The Concept Mapper (baseline §15.5 B15; doc 02 §3.4; doc 05 S6-S7).

Every approved question of a subject whose concept graph is locked is tagged with the
concept it primarily tests, cheapest signal first:

1. Lexical: a pattern from `data/lexical.toml`, checked against the locked manifest.
2. Vector: the 5 locked concepts nearest the question (B05). The model never sees more
   than these 5, and never the graph (the cost fix doc 02 is built on).
3. Pick: when no pattern matched, Flash-Lite picks one of the 5 (`concept_pick`).
4. Supporting: Flash-Lite names the other candidates that are a required solving tool
   (`concept_support`); only those at 0.75 or more are kept (conservative).

A lexical hit that is also among the 5 is `lexical+semantic`; alone it is `lexical`; a pick
is `llm`. Every mapping is a `concept_mappings` row and a `decision_log` row. One at or above
REVIEW_BELOW is applied to the question; one below goes to faculty in a `concept_map` review
item per paper, and is applied when they approve it.

After a run, each paper's L2 rows (S1: counts come from SQL, never a model) record which
locked concepts appeared in that session, and `co_tested_with` edges count concepts tested
together in one question.
"""

import asyncio
import datetime
import json
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field

from kshitij.build.contract import Context, Contract, Target, Violation
from kshitij.build.loop import BuildLoop
from kshitij.llm.gateway import Gateway
from kshitij.llm.ledger import Decision, Pool
from kshitij.llm.vectors import VectorStore
from kshitij.mapping import lexical
from kshitij.papers.transcriber import Capture
from kshitij.review.model import Conn, Draft
from kshitij.review.queue import ReviewQueue

KIND = "concept_map"
CANDIDATES = 5
SEARCH_K = 30  # searched, then narrowed to the locked manifest's concepts
REVIEW_BELOW = 0.7
SUPPORT_AT_LEAST = 0.75
PARALLEL = 8


class MapError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code = status, code


class Pick(BaseModel):
    concept_id: str = Field(min_length=1, max_length=100)
    confidence: float = Field(ge=0, le=1)
    reason: str = Field(max_length=500)


class Supporting(BaseModel):
    supporting: list[Pick] = Field(max_length=CANDIDATES)


@dataclass(frozen=True)
class Candidate:
    concept_id: str
    name: str
    similarity: float


@dataclass
class Mapped:
    question_id: str
    signal: str
    concept_id: str | None
    confidence: float
    candidates: list[Candidate]
    supporting: list[dict[str, Any]] = field(default_factory=list)
    reason: str = ""
    status: str = "applied"  # applied | review
    cost_usd: Decimal = Decimal(0)


@dataclass
class MapRun:
    subject: str
    run_id: str
    mapped: list[Mapped] = field(default_factory=list)
    skipped: int = 0  # already mapped
    review_item_ids: list[str] = field(default_factory=list)
    frequency_rows: int = 0
    co_tested_edges: int = 0

    @property
    def cost_usd(self) -> Decimal:
        return sum((m.cost_usd for m in self.mapped), Decimal(0))


def among(candidates: list[str], field_name: str) -> Any:
    """Rule: every concept id named must be one of the candidates shown."""

    def rule(data: dict[str, Any]) -> list[Violation]:
        picks = data.get("supporting") if field_name == "supporting" else [data]
        return [
            Violation(
                "candidates",
                f"{field_name}[{i}].concept_id",
                f"{p.get('concept_id')!r} is not one of the candidates",
            )
            for i, p in enumerate(picks or [])
            if isinstance(p, dict) and p.get("concept_id") not in candidates
        ]

    return rule


def candidate_list(candidates: list[Candidate]) -> str:
    return "\n".join(f"{i}. {c.concept_id} -- {c.name}" for i, c in enumerate(candidates, 1))


class Mapper:
    def __init__(
        self, pool: Pool, gateway: Gateway, vectors: VectorStore, queue: ReviewQueue
    ) -> None:
        self.pool = pool
        self.gateway = gateway
        self.vectors = vectors
        self.queue = queue
        self.patterns_path = lexical.PATTERNS

    async def run(
        self,
        subject: str,
        paper_id: str | None = None,
        cap: Decimal | None = None,
        remap: bool = False,
    ) -> MapRun:
        locked = await self._locked(subject)
        patterns, problems = lexical.load(self.patterns_path)
        problems += lexical.check(patterns, subject, locked)
        if problems:
            raise MapError(422, "bad_patterns", "; ".join(problems))
        run = MapRun(subject, f"map:{subject}:{datetime.datetime.now(datetime.UTC):%Y%m%dT%H%M%S}")
        questions, run.skipped = await self._questions(subject, paper_id, remap)
        gate = asyncio.Semaphore(PARALLEL)

        async def one(q: tuple[str, str, str]) -> Mapped:
            async with gate:
                return await self.map_one(q[0], q[2], subject, locked, patterns, run.run_id, cap)

        run.mapped = list(await asyncio.gather(*(one(q) for q in questions)))
        paper_of = {q[0]: q[1] for q in questions}
        for paper in sorted({q[1] for q in questions}):
            mine = [m for m in run.mapped if paper_of[m.question_id] == paper]
            await self._record(mine, run.run_id)
            item = await self._stage(paper, subject, [m for m in mine if m.status == "review"])
            if item:
                run.review_item_ids.append(item)
        async with self.pool.connection() as conn, conn.transaction():
            for paper in sorted({q[1] for q in questions}):
                run.frequency_rows += await frequency(conn, paper, subject)
            run.co_tested_edges = await co_tested(conn, subject)
        return run

    async def map_one(
        self,
        question_id: str,
        text: str,
        subject: str,
        locked: set[str],
        patterns: list[lexical.Pattern],
        run_id: str,
        cap: Decimal | None,
    ) -> Mapped:
        candidates = await self._candidates(text, subject, locked)
        ids = [c.concept_id for c in candidates]
        hit = lexical.match(patterns, subject, text)
        cost = Decimal(0)
        if hit is not None:
            signal = "lexical+semantic" if hit.concept_id in ids else "lexical"
            out = Mapped(
                question_id,
                signal,
                hit.concept_id,
                hit.confidence,
                candidates,
                reason=f"matched /{hit.regex.pattern}/",
            )
        elif not candidates:
            return Mapped(
                question_id,
                "llm",
                None,
                0.0,
                [],
                reason="no locked concept is near",
                status="review",
            )
        else:
            pick, spent = await self._ask(
                "concept_pick", Pick, question_id, subject, text, candidates, ids, run_id, cap
            )
            cost += spent
            if pick is None:
                return Mapped(
                    question_id,
                    "llm",
                    None,
                    0.0,
                    candidates,
                    status="review",
                    reason="the pick failed its checks twice",
                    cost_usd=cost,
                )
            out = Mapped(
                question_id,
                "llm",
                pick["concept_id"],
                float(pick["confidence"]),
                candidates,
                reason=str(pick["reason"]),
            )
        others = [c for c in candidates if c.concept_id != out.concept_id]
        if others:
            found, spent = await self._ask(
                "concept_support",
                Supporting,
                question_id,
                subject,
                text,
                others,
                [c.concept_id for c in others],
                run_id,
                cap,
                primary=out.concept_id,
            )
            cost += spent
            out.supporting = [
                s
                for s in (found or {}).get("supporting", [])
                if float(s["confidence"]) >= SUPPORT_AT_LEAST
            ]
        out.cost_usd = cost
        out.status = "applied" if out.confidence >= REVIEW_BELOW else "review"
        return out

    async def _ask(
        self,
        task: str,
        schema: type[BaseModel],
        question_id: str,
        subject: str,
        text: str,
        candidates: list[Candidate],
        ids: list[str],
        run_id: str,
        cap: Decimal | None,
        primary: str | None = None,
    ) -> tuple[dict[str, Any] | None, Decimal]:
        variables = {"subject": subject, "question": text, "candidates": candidate_list(candidates)}
        if primary is not None:
            variables["primary"] = primary

        async def read(target: Target) -> Context:
            return Context(variables, None, (f"question:{question_id}",))

        contract = Contract(
            name=task,
            task=task,
            version="v1",
            tier="fill",  # Gemini 3.5 Flash-Lite (doc 02 §3.4)
            schema=schema,
            entity_type="question",
            review_kind=KIND,
            context=read,
            rules=(among(ids, "supporting" if task == "concept_support" else "pick"),),
            escalate_to=None,
            description="B15: concept mapping, one question against its 5 candidates",
        )
        capture = Capture()
        loop = BuildLoop(self.gateway, self.gateway.ledger, capture)
        outcome = await loop.run(contract, Target(question_id, subject), run_id, cap)
        payload = capture.draft.payload if capture.draft else None
        return (payload if outcome.status == "staged" else None), outcome.cost_usd

    async def _candidates(self, text: str, subject: str, locked: set[str]) -> list[Candidate]:
        hits, _ = await self.vectors.search_concepts(text, k=SEARCH_K, subject=subject)
        return [
            Candidate(h.concept_id, h.name, round(h.similarity, 4))
            for h in hits
            if h.concept_id in locked
        ][:CANDIDATES]

    async def _locked(self, subject: str) -> set[str]:
        async with self.pool.connection() as conn:
            lock = await (
                await conn.execute("SELECT 1 FROM manifest_locks WHERE subject = %s", (subject,))
            ).fetchone()
            if lock is None:
                raise MapError(
                    409, "not_locked", f"the {subject} concept graph is not locked yet (B10)"
                )
            rows = await (
                await conn.execute(
                    "SELECT concept_id FROM node_manifest WHERE subject = %s", (subject,)
                )
            ).fetchall()
        return {str(r[0]) for r in rows}

    async def _questions(
        self, subject: str, paper_id: str | None, remap: bool
    ) -> tuple[list[tuple[str, str, str]], int]:
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT q.question_id, q.paper_id, q.question_text, "
                    "EXISTS (SELECT 1 FROM concept_mappings m WHERE m.question_id = q.question_id) "
                    "FROM questions q WHERE NOT q.fixture AND q.status <> 'draft' "
                    "AND q.subject = %s AND q.paper_id IS NOT NULL "
                    "AND (%s::text IS NULL OR q.paper_id = %s) AND btrim(q.question_text) <> '' "
                    "ORDER BY q.question_id",
                    (subject, paper_id, paper_id),
                )
            ).fetchall()
        todo = [(str(r[0]), str(r[1]), str(r[2])) for r in rows if remap or not r[3]]
        return todo, len(rows) - len(todo)

    async def _record(self, mapped: list[Mapped], run_id: str) -> None:
        async with self.pool.connection() as conn, conn.transaction():
            for m in mapped:
                await conn.execute(
                    "INSERT INTO concept_mappings (question_id, run_id, signal, concept_id, "
                    "confidence, candidates, supporting, reason, status, cost_usd) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (
                        m.question_id,
                        run_id,
                        m.signal,
                        m.concept_id,
                        m.confidence,
                        json.dumps([c.__dict__ for c in m.candidates]),
                        json.dumps(m.supporting),
                        m.reason,
                        m.status,
                        m.cost_usd,
                    ),
                )
                if m.status == "applied":
                    await apply(
                        conn, m.question_id, m.concept_id, m.confidence, m.signal, m.supporting
                    )
        for m in mapped:
            await self.gateway.ledger.record_decision(
                Decision(
                    kind="concept_mapping",
                    entity_type="question",
                    entity_id=m.question_id,
                    outcome=f"{m.status}:{m.concept_id or 'none'}",
                    actor="model" if m.signal == "llm" else "system",
                    reason=f"{m.signal}: {m.reason}"[:500],
                    confidence=Decimal(str(round(m.confidence, 3))),
                    alternatives={
                        "candidates": [c.concept_id for c in m.candidates],
                        "supporting": [s["concept_id"] for s in m.supporting],
                    },
                    inputs_ref=(f"question:{m.question_id}",),
                )
            )

    async def _stage(self, paper_id: str, subject: str, review: list[Mapped]) -> str | None:
        """One `concept_map` item per paper with every mapping below REVIEW_BELOW."""
        if not review:
            return None
        payload = {
            "paper_id": paper_id,
            "subject": subject,
            "questions": [
                {
                    "question_id": m.question_id,
                    "concept_id": m.concept_id,
                    "confidence": m.confidence,
                    "signal": m.signal,
                    "reason": m.reason,
                    "candidates": [c.concept_id for c in m.candidates],
                    "supporting": [s["concept_id"] for s in m.supporting],
                }
                for m in review
            ],
        }
        flags = tuple(
            {
                "code": "low_confidence",
                "field": f"questions[{i}]",
                "message": f"{m.question_id}: confidence {m.confidence:.2f}",
            }
            for i, m in enumerate(review)
        )
        item = await self.queue.submit(
            Draft(
                kind=KIND,
                subject=subject,
                entity_type="paper_mapping",
                entity_id=f"{paper_id}:{subject}",
                payload=payload,
                submitted_by="concept-mapper",
                source_ref={
                    "kind": "questions",
                    "title": f"{paper_id}: {subject} concepts to check",
                    "question_ids": [m.question_id for m in review],
                },
                flags=flags,
            )
        )
        return str(item) if item is not None else None


async def apply(
    conn: Conn,
    question_id: str,
    concept_id: str | None,
    confidence: float,
    signal: str,
    supporting: list[dict[str, Any]],
) -> None:
    """Write a mapping to the question and its supporting concepts (replacing earlier ones)."""
    await conn.execute(
        "UPDATE questions SET primary_concept_id = %s, concept_confidence = %s, "
        "concept_signal = %s, is_multi_concept = %s, updated_at = now() WHERE question_id = %s",
        (concept_id, confidence, signal, bool(supporting), question_id),
    )
    await conn.execute(
        "DELETE FROM question_supporting_concepts WHERE question_id = %s", (question_id,)
    )
    for s in supporting:
        await conn.execute(
            "INSERT INTO question_supporting_concepts (question_id, concept_id, confidence) "
            "VALUES (%s, %s, %s)",
            (question_id, s["concept_id"], float(s.get("confidence", 1.0))),
        )


async def frequency(conn: Conn, paper_id: str, subject: str) -> int:
    """S7: one L2 row per locked concept of the subject for this paper's session: appeared
    if any of the paper's questions has it as primary or supporting concept. Counts come
    from SQL (S1). Re-runs replace the session's rows."""
    rows = await (
        await conn.execute(
            "INSERT INTO exam_overlay_yearly_frequency (concept_id, exam_type, year, session, "
            "appeared) SELECT m.concept_id, p.exam_type, p.year, coalesce(p.session, ''), "
            "EXISTS (SELECT 1 FROM questions q LEFT JOIN question_supporting_concepts s "
            "USING (question_id) WHERE q.paper_id = p.paper_id "
            "AND m.concept_id IN (q.primary_concept_id, s.concept_id)) "
            "FROM node_manifest m, papers p WHERE m.subject = %s AND p.paper_id = %s "
            "ON CONFLICT (concept_id, exam_type, year, session) "
            "DO UPDATE SET appeared = excluded.appeared RETURNING 1",
            (subject, paper_id),
        )
    ).fetchall()
    return len(rows)


async def co_tested(conn: Conn, subject: str) -> int:
    """`co_tested_with` edges: pairs of concepts tested together in one question (primary
    with supporting, or two supporting), counted over the subject's mapped questions. Kept
    for faculty (not approved); recomputed on each run."""
    rows = await (
        await conn.execute(
            "WITH tagged AS (SELECT q.question_id, q.primary_concept_id AS concept_id "
            "FROM questions q WHERE q.subject = %(s)s AND q.primary_concept_id IS NOT NULL "
            "UNION SELECT s.question_id, s.concept_id FROM question_supporting_concepts s "
            "JOIN questions q USING (question_id) WHERE q.subject = %(s)s), "
            "total AS (SELECT count(DISTINCT question_id)::float AS n FROM tagged), "
            "pairs AS (SELECT a.concept_id AS a, b.concept_id AS b, count(*) AS n "
            "FROM tagged a JOIN tagged b ON a.question_id = b.question_id "
            "AND a.concept_id < b.concept_id GROUP BY 1, 2) "
            "INSERT INTO concept_edges (from_concept_id, to_concept_id, edge_type, "
            "co_occurrence_count, co_occurrence_freq) "
            "SELECT a, b, 'co_tested_with', n, n / (SELECT n FROM total) FROM pairs "
            "ON CONFLICT (from_concept_id, to_concept_id, edge_type) DO UPDATE SET "
            "co_occurrence_count = excluded.co_occurrence_count, "
            "co_occurrence_freq = excluded.co_occurrence_freq RETURNING 1",
            {"s": subject},
        )
    ).fetchall()
    return len(rows)
