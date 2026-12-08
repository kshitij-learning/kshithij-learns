"""The graph build (baseline §15.5 B10; doc 04), on the B18 loop.

- Pass 1, `hierarchy`: one call per chapter (owner, 3 Dec 2026: a whole subject's
  hierarchy with a citation on every node does not fit the reason tier's output), with
  that chapter's CBSE lines and the subject's JEE section. A passing chapter is written as
  draft nodes, its concepts embedded, near-duplicates flagged, and staged for faculty as
  one `graph_chapter` item.
- Pass 2, `properties`: approved concepts, 20 per call, names and paths only (the sources
  are not resent). Passing output is written directly; failures go to the human queue.
- Pass 3, `edges`: one call per approved chapter once every chapter is decided, with the
  subject's approved concepts as candidates; staged per chapter as a `graph_edges` item.
- `lock`: the P1 gate (every chapter decided, edges approved, properties written, no cycle,
  the manifest holds only graph concepts), then the manifest lock.

Runs are re-runnable: an approved or pending chapter is skipped without a call.
"""

import asyncio
import datetime
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any
from uuid import UUID

from opentelemetry import trace

from kshitij.build.contract import Context, Contract, Target
from kshitij.build.loop import BuildLoop, Outcome
from kshitij.graph import rules, store
from kshitij.graph.sources import Chapter, SubjectSources, load, recorded
from kshitij.llm.gateway import Gateway
from kshitij.llm.ledger import Pool
from kshitij.llm.vectors import VectorStore
from kshitij.orchestrator.manifest import Manifest
from kshitij.review.model import Draft, ReviewKind
from kshitij.review.queue import ReviewQueue

BY = "build-loop"
NEAR_DUPLICATE = 0.92
BATCH = 20
# Pass 3 calls carry every earlier chapter's concepts as candidates, so later chapters ran
# past the gateway's 60 s three times in a row live (8 Dec 2026); owner chose a longer limit
# for these calls only over lower thinking (baseline v0.35).
EDGES_TIMEOUT_SECONDS = 150.0
CONCURRENT = 4  # chapters in flight per run; the gateway's tier limits still apply


class GraphError(Exception):
    def __init__(self, status: int, code: str, message: str, problems: list[str] | None = None):
        super().__init__(message)
        self.status, self.code, self.problems = status, code, problems or []


@dataclass(frozen=True)
class StepRun:
    """What one run did for one chapter or batch."""

    entity_id: str
    status: str  # staged | human | written | skipped
    reason: str = ""
    item_id: UUID | None = None
    flags: tuple[dict[str, Any], ...] = ()
    outcome: Outcome | None = None

    @property
    def cost_usd(self) -> Decimal:
        return self.outcome.cost_usd if self.outcome else Decimal(0)


class Capture:
    """Stands in for the review queue inside the loop, so the builder decides what is
    staged (draft nodes and flags first) while the pending check stays the queue's."""

    def __init__(self, queue: ReviewQueue) -> None:
        self.queue = queue
        self.draft: Draft | None = None

    async def pending(self, kind: str, entity_type: str, entity_id: str) -> bool:
        return await self.queue.pending(kind, entity_type, entity_id)

    async def submit(self, draft: Draft) -> UUID:
        self.draft = draft
        return UUID(int=0)


@dataclass
class Report:
    subject: str
    chapters: list[store.ChapterState]
    uncovered_units: list[dict[str, Any]]
    concepts: int
    approved_concepts: int
    ext_nodes: int
    edges: int
    missing_phrasing: int
    cbse_only: int
    stale_citations: int
    sources: dict[str, str]
    sources_match_cut: bool
    locked: bool
    cost_usd: Decimal
    problems: list[str] = field(default_factory=list)


def _grade(chapter: Chapter) -> str:
    return {11: "XI", 12: "XII"}[chapter.grade]


def _context(
    variables: dict[str, str], title: str, text: str, ref: str
) -> Callable[[Target], Awaitable[Context]]:
    async def read(target: Target) -> Context:
        return Context(variables, {"kind": "text", "title": title, "text": text}, (ref,))

    return read


def hierarchy_variables(src: SubjectSources, chapter: Chapter) -> dict[str, str]:
    """Pass 1's prompt variables for one chapter: its CBSE lines and the subject's JEE
    section, numbered; a JEE-only chapter is pointed at its JEE units."""
    units = [u for u in src.units() if u.label in chapter.jee_units]
    focus = ""
    if units:
        spans = ", ".join(f"{u.label} ({u.title}): JEE.{u.start}-JEE.{u.end}" for u in units)
        focus = f"JEE examines this chapter as {spans}. Build it mainly from those lines.\n"
    return {
        "subject": src.subject,
        "chapter_id": chapter.chapter_id,
        "chapter_name": chapter.name,
        "grade": _grade(chapter),
        "focus": focus,
        "cbse_lines": src.numbered("CBSE", *chapter.cbse) if chapter.cbse else "(none)",
        "jee_lines": src.numbered("JEE"),
    }


def hierarchy_contract(src: SubjectSources, chapter: Chapter) -> Contract:
    variables = hierarchy_variables(src, chapter)
    cbse = variables["cbse_lines"]
    return Contract(
        name="graph_hierarchy",
        task="graph_hierarchy",
        version="v1",
        tier="reason",
        schema=rules.ChapterHierarchy,
        entity_type="chapter",
        review_kind="graph_chapter",
        context=_context(
            variables, f"{chapter.name}: CBSE lines", cbse, f"chapter:{chapter.chapter_id}"
        ),
        rules=rules.hierarchy_rules(src, chapter),
        description="B10 Pass 1: one chapter's topic groups, subtopics and concepts, cited",
    )


def properties_contract(subject: str, entity: str, lines: list[tuple[str, str, str]]) -> Contract:
    text = "\n".join(f"- {cid} | {name} | {path}" for cid, name, path in lines)
    return Contract(
        name="graph_properties",
        task="graph_properties",
        version="v1",
        tier="fill",
        schema=rules.Properties,
        entity_type="concept_batch",
        review_kind="graph_properties",
        context=_context({"subject": subject, "nodes": text}, "Concepts", text, f"batch:{entity}"),
        rules=rules.property_rules(c for c, _, _ in lines),
        description="B10 Pass 2: typical question phrasings, 20 concepts per call",
    )


def edges_contract(
    subject: str,
    chapter: Chapter,
    names: dict[str, str],
    targets: list[str],
    order: dict[str, int],
    ext: list[tuple[str, str]],
    approved: list[tuple[str, str]],
) -> Contract:
    variables = {
        "subject": subject,
        "chapter_id": chapter.chapter_id,
        "chapter_name": chapter.name,
        "targets": "\n".join(f"- {t} | {names[t]}" for t in targets),
        "candidates": "\n".join(f"- {c} | {names[c]} | {o}" for c, o in order.items()),
        "ext_nodes": "\n".join(f"- {c} | {n}" for c, n in ext) or "(none yet)",
        "approved": "\n".join(f"- {a} -> {b}" for a, b in approved) or "(none yet)",
    }
    return Contract(
        name="graph_edges",
        task="graph_edges",
        version="v1",
        tier="reason",
        schema=rules.ChapterEdges,
        entity_type="chapter",
        review_kind="graph_edges",
        context=_context(
            variables,
            f"{chapter.name}: target concepts",
            variables["targets"],
            f"chapter:{chapter.chapter_id}",
        ),
        rules=rules.edge_rules(
            chapter.chapter_id, targets, [*order, *(c for c, _ in ext)], approved
        ),
        description="B10 Pass 3: prerequisite edges into one chapter",
        timeout_seconds=EDGES_TIMEOUT_SECONDS,
    )


def _validate(
    schema: type, checks: Callable[[dict[str, Any]], tuple[Any, ...]]
) -> Callable[[dict[str, Any]], list[str]]:
    def validate(payload: dict[str, Any]) -> list[str]:
        try:
            data = schema.model_validate(payload).model_dump(mode="json")  # type: ignore[attr-defined]
        except ValueError as exc:
            return [" ".join(str(exc).split())]
        try:
            found = checks(data)
        except (KeyError, ValueError) as exc:
            return [str(exc)]
        return [v.text() for rule in found for v in rule(data)]

    return validate


def _chapter_checks(data: dict[str, Any]) -> tuple[Any, ...]:
    try:
        src = load(store.subject_of(data["chapter_id"]))
        chapter = src.chapter(data["chapter_id"])
    except KeyError as exc:
        raise ValueError(f"chapter_id: no chapter {data['chapter_id']!r}") from exc
    return rules.hierarchy_rules(src, chapter)


def _edge_checks(data: dict[str, Any]) -> tuple[Any, ...]:
    # Endpoints and cycles need the database: checked again when the edit is applied.
    rules_ = rules.edge_rules(data["chapter_id"], (), (), ())
    return (rules_[1],) if data["new_nodes"] else ()


def _property_checks(data: dict[str, Any]) -> tuple[Any, ...]:
    return rules.property_rules(n["concept_id"] for n in data["nodes"])


GRAPH_KINDS = {
    "graph_chapter": ReviewKind(
        "graph_chapter", _validate(rules.ChapterHierarchy, _chapter_checks), store.apply_chapter
    ),
    "graph_properties": ReviewKind(
        "graph_properties", _validate(rules.Properties, _property_checks), store.apply_properties
    ),
    "graph_edges": ReviewKind(
        "graph_edges", _validate(rules.ChapterEdges, _edge_checks), store.apply_edges
    ),
}


class GraphBuilder:
    def __init__(
        self,
        pool: Pool,
        gateway: Gateway,
        queue: ReviewQueue,
        vectors: VectorStore,
        tracer: trace.Tracer | None = None,
    ) -> None:
        self.pool = pool
        self.gateway = gateway
        self.queue = queue
        self.vectors = vectors
        self.tracer = tracer or trace.get_tracer("kshitij.graph")

    def _run_id(self, subject: str, step: str) -> str:
        return f"graph:{subject}:{step}:{datetime.datetime.now(datetime.UTC):%Y%m%dT%H%M%S}"

    async def _loop(
        self, contract: Contract, target: Target, run_id: str, cap: Decimal | None
    ) -> tuple[Outcome, Draft | None]:
        capture = Capture(self.queue)
        loop = BuildLoop(self.gateway, self.gateway.ledger, capture)
        outcome = await loop.run(contract, target, run_id, cap)
        return outcome, capture.draft

    async def _subject(self, subject: str) -> tuple[SubjectSources, dict[str, store.ChapterState]]:
        try:
            src = load(subject)
        except Exception as exc:
            raise GraphError(404, "not_found", str(exc)) from exc
        async with self.pool.connection() as conn:
            if await store.locked(conn, subject):
                raise GraphError(409, "locked", f"the manifest for {subject} is locked")
            return src, await store.chapter_states(conn, src)

    @staticmethod
    def _pick(src: SubjectSources, chapter_ids: list[str] | None) -> list[Chapter]:
        if chapter_ids is None:
            return list(src.chapters)
        known = {c.chapter_id for c in src.chapters}
        unknown = [c for c in chapter_ids if c not in known]
        if unknown:
            raise GraphError(422, "unknown_chapter", f"not chapters of {src.subject}: {unknown}")
        return [c for c in src.chapters if c.chapter_id in set(chapter_ids)]

    # --- Pass 1 ---------------------------------------------------------------------------

    async def hierarchy(
        self, subject: str, chapter_ids: list[str] | None = None, cap: Decimal | None = None
    ) -> list[StepRun]:
        src, states = await self._subject(subject)
        async with self.pool.connection() as conn:
            await store.record_sources(conn, src)
        run_id = self._run_id(subject, "hierarchy")
        gate = asyncio.Semaphore(CONCURRENT)

        async def one(chapter: Chapter) -> StepRun:
            state = states[chapter.chapter_id]
            if state.state in ("approved", "pending") or state.excluded:
                reason = "excluded" if state.excluded else state.state
                return StepRun(chapter.chapter_id, "skipped", reason)
            async with gate:
                return await self._chapter(src, chapter, run_id, cap)

        with self.tracer.start_as_current_span("graph.hierarchy") as span:
            span.set_attribute("kshitij.graph.subject", subject)
            return list(await asyncio.gather(*(one(c) for c in self._pick(src, chapter_ids))))

    async def _chapter(
        self, src: SubjectSources, chapter: Chapter, run_id: str, cap: Decimal | None
    ) -> StepRun:
        contract = hierarchy_contract(src, chapter)
        target = Target(entity_id=chapter.chapter_id, subject=src.subject)
        outcome, draft = await self._loop(contract, target, run_id, cap)
        if outcome.status == "skipped" or draft is None:
            return StepRun(chapter.chapter_id, "skipped", "pending", outcome=outcome)
        if outcome.status == "human":
            item = await self.queue.submit(draft)
            return StepRun(
                chapter.chapter_id, "human", "failed its checks", item, draft.flags, outcome
            )
        async with self.pool.connection() as conn, conn.transaction():
            nodes = await store.stable_ids(conn, chapter, draft.payload["nodes"])
            await store.write_chapter(conn, src, chapter, nodes, "draft", BY)
        payload = {"chapter_id": chapter.chapter_id, "nodes": nodes}
        concepts = [n["concept_id"] for n in nodes if n["level"] == 5]
        await self.vectors.backfill("concepts", concepts, run_id)
        flags = (*rules.hierarchy_flags(src, payload), *await self._near_duplicates(concepts))
        item = await self.queue.submit(
            Draft(
                kind=draft.kind,
                subject=src.subject,
                entity_type=draft.entity_type,
                entity_id=chapter.chapter_id,
                payload=payload,
                submitted_by=BY,
                source_ref=draft.source_ref,
                flags=tuple(flags),
            )
        )
        return StepRun(chapter.chapter_id, "staged", "", item, tuple(flags), outcome)

    async def _near_duplicates(self, concepts: list[str]) -> list[dict[str, Any]]:
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT a.concept_id, b.concept_id, 1 - (a.embedding <=> b.embedding) "
                    "FROM concept_nodes a JOIN concept_nodes b ON b.subject = a.subject "
                    "AND b.level = 5 AND b.concept_id <> a.concept_id AND NOT b.fixture "
                    "AND b.embedding IS NOT NULL AND b.embedding_model = a.embedding_model "
                    "AND b.embedding_dim = a.embedding_dim "
                    "WHERE a.concept_id = ANY(%s) AND a.embedding IS NOT NULL "
                    "AND 1 - (a.embedding <=> b.embedding) >= %s ORDER BY 1, 3 DESC",
                    (concepts, NEAR_DUPLICATE),
                )
            ).fetchall()
        return [
            {
                "code": "near_duplicate",
                "field": str(a),
                "message": f"{a} is {float(s):.2f} similar to {b}; merge or tell them apart",
            }
            for a, b, s in rows
        ]

    # --- Pass 2 ---------------------------------------------------------------------------

    async def properties(self, subject: str, cap: Decimal | None = None) -> list[StepRun]:
        await self._subject(subject)
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT c.concept_id, c.name, coalesce(c.chapter_id, 'EXT'), "
                    "coalesce(ch.name || ' > ' || t.name || ' > ' || s.name, 'foundational skill') "
                    "FROM concept_nodes c "
                    "LEFT JOIN concept_nodes s ON s.concept_id = c.parent_id "
                    "LEFT JOIN concept_nodes t ON t.concept_id = s.parent_id "
                    "LEFT JOIN concept_nodes ch ON ch.concept_id = c.chapter_id "
                    "WHERE c.subject = %s AND c.level = 5 AND c.status = 'approved' "
                    "AND NOT c.fixture AND c.typical_phrasing IS NULL "
                    "ORDER BY coalesce(ch.position, 999), c.chapter_id, c.position, c.concept_id",
                    (subject,),
                )
            ).fetchall()
        groups: dict[str, list[tuple[str, str, str]]] = {}
        for cid, name, chapter_id, path in rows:
            groups.setdefault(str(chapter_id), []).append((str(cid), str(name), str(path)))
        batches = [
            (f"{chapter_id}#{k // BATCH + 1}", lines[k : k + BATCH])
            for chapter_id, lines in groups.items()
            for k in range(0, len(lines), BATCH)
        ]
        run_id = self._run_id(subject, "properties")
        gate = asyncio.Semaphore(CONCURRENT)

        async def one(entity: str, lines: list[tuple[str, str, str]]) -> StepRun:
            async with gate:
                contract = properties_contract(subject, entity, lines)
                outcome, draft = await self._loop(
                    contract, Target(entity_id=entity, subject=subject), run_id, cap
                )
            if outcome.status == "skipped" or draft is None:
                return StepRun(entity, "skipped", "pending", outcome=outcome)
            if outcome.status == "human":
                item = await self.queue.submit(draft)
                return StepRun(entity, "human", "failed its checks", item, draft.flags, outcome)
            async with self.pool.connection() as conn, conn.transaction():
                await store.write_properties(conn, draft.payload["nodes"])
            return StepRun(entity, "written", "", None, (), outcome)

        return list(await asyncio.gather(*(one(e, lines) for e, lines in batches)))

    # --- Pass 3 ---------------------------------------------------------------------------

    async def edges(
        self, subject: str, chapter_ids: list[str] | None = None, cap: Decimal | None = None
    ) -> list[StepRun]:
        src, states = await self._subject(subject)
        undecided = [s.chapter.chapter_id for s in states.values() if not s.done]
        if undecided:
            raise GraphError(
                409,
                "hierarchy_not_approved",
                "every chapter must be approved, or rejected as off_syllabus, "
                "before edges are built",
                undecided,
            )
        run_id = self._run_id(subject, "edges")
        out = []
        # One chapter at a time, in teaching order, so each call sees the edges approved so far.
        for chapter in self._pick(src, chapter_ids):
            state = states[chapter.chapter_id]
            if state.excluded or state.edges in ("approved", "pending"):
                reason = "excluded" if state.excluded else f"edges {state.edges}"
                out.append(StepRun(chapter.chapter_id, "skipped", reason))
                continue
            out.append(await self._edges(src, chapter, run_id, cap))
        return out

    async def _edges(
        self, src: SubjectSources, chapter: Chapter, run_id: str, cap: Decimal | None
    ) -> StepRun:
        async with self.pool.connection() as conn:
            targets, order, ext, approved = await store.edge_context(
                conn, src.subject, chapter.chapter_id
            )
            names: dict[str, str] = dict(
                await (
                    await conn.execute(
                        "SELECT concept_id, name FROM concept_nodes WHERE subject = %s",
                        (src.subject,),
                    )
                ).fetchall()
            )
        if not targets:
            return StepRun(chapter.chapter_id, "skipped", "no approved concepts")
        contract = edges_contract(src.subject, chapter, names, targets, order, ext, approved)
        outcome, draft = await self._loop(
            contract, Target(entity_id=chapter.chapter_id, subject=src.subject), run_id, cap
        )
        if outcome.status == "skipped" or draft is None:
            return StepRun(chapter.chapter_id, "skipped", "pending", outcome=outcome)
        flags = draft.flags
        if outcome.status == "staged":
            flags = tuple(rules.edge_flags(draft.payload, order))
        item = await self.queue.submit(
            Draft(
                kind=draft.kind,
                subject=src.subject,
                entity_type=draft.entity_type,
                entity_id=chapter.chapter_id,
                payload=draft.payload,
                submitted_by=BY,
                source_ref=draft.source_ref,
                flags=flags,
            )
        )
        status = "staged" if outcome.status == "staged" else "human"
        return StepRun(chapter.chapter_id, status, "", item, flags, outcome)

    # --- report and lock ------------------------------------------------------------------

    async def report(self, subject: str) -> Report:
        try:
            src = load(subject)
        except Exception as exc:
            raise GraphError(404, "not_found", str(exc)) from exc
        async with self.pool.connection() as conn:
            states = await store.chapter_states(conn, src)
            cited = await (
                await conn.execute(
                    "SELECT DISTINCT s.line FROM concept_sources s JOIN concept_nodes c "
                    "USING (concept_id) WHERE c.subject = %s AND s.source = 'JEE'",
                    (subject,),
                )
            ).fetchall()
            totals = await (
                await conn.execute(
                    "SELECT count(*) FILTER (WHERE level = 5 AND concept_id NOT LIKE 'EXT.%%'), "
                    "count(*) FILTER (WHERE level = 5 AND status <> 'draft' "
                    "AND concept_id NOT LIKE 'EXT.%%'), "
                    "count(*) FILTER (WHERE concept_id LIKE 'EXT.%%'), "
                    "count(*) FILTER (WHERE level = 5 AND status <> 'draft' "
                    "AND typical_phrasing IS NULL), "
                    "count(*) FILTER (WHERE level = 5 AND concept_id NOT LIKE 'EXT.%%' AND NOT "
                    "EXISTS (SELECT 1 FROM concept_sources s WHERE s.concept_id = "
                    "concept_nodes.concept_id AND s.source = 'JEE')) "
                    "FROM concept_nodes WHERE subject = %s AND NOT fixture",
                    (subject,),
                )
            ).fetchone()
            edges = await (
                await conn.execute(
                    "SELECT count(*) FROM concept_edges e JOIN concept_nodes t "
                    "ON t.concept_id = e.to_concept_id WHERE t.subject = %s "
                    "AND e.edge_type = 'prerequisite'",
                    (subject,),
                )
            ).fetchone()
            stale = await (
                await conn.execute(
                    "SELECT count(*) FROM concept_sources s JOIN concept_nodes c USING "
                    "(concept_id) WHERE c.subject = %s AND s.source_sha256 <> "
                    "CASE s.source WHEN 'JEE' THEN %s ELSE %s END",
                    (subject, src.hashes["JEE"], src.hashes["CBSE"]),
                )
            ).fetchone()
            cost = await (
                await conn.execute(
                    "SELECT coalesce(sum(cost_usd), 0) FROM llm_calls WHERE task LIKE 'graph%%' "
                    "AND (entity_id LIKE %s OR entity_id = %s)",
                    (f"{src.prefix}.%", subject),
                )
            ).fetchone()
            is_locked = await store.locked(conn, subject)
        lines = {int(r[0]) for r in cited}
        uncovered = [
            {"unit": u.label, "title": u.title, "lines": f"JEE.{u.start}-JEE.{u.end}"}
            for u in src.units()
            if not any(u.start <= n <= u.end for n in lines)
        ]
        assert totals is not None  # noqa: S101
        assert edges is not None  # noqa: S101
        assert stale is not None  # noqa: S101
        assert cost is not None  # noqa: S101 - aggregates return a row
        committed = recorded().get(subject, {})
        return Report(
            subject=subject,
            chapters=list(states.values()),
            uncovered_units=uncovered,
            concepts=int(totals[0]),
            approved_concepts=int(totals[1]),
            ext_nodes=int(totals[2]),
            missing_phrasing=int(totals[3]),
            cbse_only=int(totals[4]),
            edges=int(edges[0]),
            stale_citations=int(stale[0]),
            sources=dict(src.hashes),
            sources_match_cut=committed.get("JEE") == src.hashes["JEE"]
            and committed.get("CBSE") == src.hashes["CBSE"],
            locked=is_locked,
            cost_usd=Decimal(str(cost[0])),
        )

    async def lock(self, subject: str, by: str) -> Report:
        """The P1 gate (doc 00): refuse with every problem named, or lock the manifest."""
        report = await self.report(subject)
        if report.locked:
            return report
        problems = []
        undecided = [s.chapter.chapter_id for s in report.chapters if not s.done]
        if undecided:
            problems.append(f"chapters not approved: {', '.join(undecided)}")
        approved = [s for s in report.chapters if s.state == "approved"]
        if not approved:
            problems.append("no chapter is approved")
        no_edges = [s.chapter.chapter_id for s in approved if s.edges != "approved"]
        if no_edges:
            problems.append(f"edges not approved: {', '.join(no_edges)}")
        if report.missing_phrasing:
            problems.append(f"{report.missing_phrasing} concepts have no typical phrasing (Pass 2)")
        async with self.pool.connection() as conn:
            pending = await (
                await conn.execute(
                    "SELECT count(*) FROM review_items WHERE subject = %s AND state = 'pending' "
                    "AND kind LIKE 'graph%%'",
                    (subject,),
                )
            ).fetchone()
            edges = await (
                await conn.execute(
                    "SELECT e.from_concept_id, e.to_concept_id FROM concept_edges e "
                    "JOIN concept_nodes t ON t.concept_id = e.to_concept_id "
                    "WHERE t.subject = %s AND e.edge_type = 'prerequisite'",
                    (subject,),
                )
            ).fetchall()
            foreign = await (
                await conn.execute(
                    "SELECT m.concept_id FROM node_manifest m LEFT JOIN concept_nodes c "
                    "USING (concept_id) WHERE m.subject = %s AND (c.status IS DISTINCT FROM "
                    "'approved' OR c.chapter_id IS NULL) ORDER BY 1",
                    (subject,),
                )
            ).fetchall()
            ids = await (
                await conn.execute(
                    "SELECT concept_id FROM concept_nodes WHERE subject = %s AND level = 5 "
                    "AND status = 'approved' AND NOT fixture",
                    (subject,),
                )
            ).fetchall()
        if pending and int(pending[0]):
            problems.append(f"{int(pending[0])} graph review items are still pending")
        cycle = rules.find_cycle((str(a), str(b)) for a, b in edges)
        if cycle:
            problems.append("the prerequisite edges have a cycle: " + " -> ".join(cycle))
        if foreign:
            problems.append(
                "the manifest holds nodes outside the approved graph: "
                + ", ".join(str(r[0]) for r in foreign)
            )
        if problems:
            raise GraphError(409, "gate_not_met", f"{subject} cannot be locked yet", problems)
        await self.vectors.backfill("concepts", [str(r[0]) for r in ids])
        await Manifest(self.pool).lock(subject, by)
        return await self.report(subject)
