"""Transcription (baseline §15.5 B12; doc 05 S2-S3), on the B18 loop.

For each subject of a `valid` paper: send the subject's pages as a PDF with the questions the
layout parser expects, on the reason tier with thinking low; check the output; repair once.
If it still fails, or the model does not answer in time (seen live on 7 Dec: a whole
Chemistry subject timed out on every try), the chunk shrinks (subject → section → halves)
and each part is tried again; a part that cannot shrink further goes to faculty as it is,
flagged, never guessed. A single question that times out is an outage and stops the run.
The subject is then staged as one `paper_subject` review item: its questions with their NTA
ids, the pages beside them, and a flag on every question that needs a look (uncertain, has a
diagram, was retried, or failed).

Every chunk's final output is kept in `source.transcriptions` (S6). Approval writes
`questions`, `question_options`, `question_assets` and `source.question_text_raw`, as
`approved`: students see none of it until a content release publishes it (B25).

A run is re-runnable: a subject with a pending or approved item is skipped without a call.

A request has a time budget, so it ends well inside Cloud Run's 300 s request limit (seen live
on 4 Dec: a Chemistry subject that shrank to ~30 calls ran past it). The parts of a failed
chunk are read in parallel, a few at a time; once the budget is spent no new chunk starts, the
calls in flight finish, and the subject comes back `partial` with nothing staged. The next
request reads it again from the top: every call that already finished replays free and fast
from the gateway's result cache (`llm_results`), so it carries on where the last one stopped.
"""

import asyncio
import datetime
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID

from opentelemetry import trace

from kshitij.build.contract import Context, Contract, Target, Violation
from kshitij.build.loop import BuildLoop, Outcome
from kshitij.llm.gateway import Gateway
from kshitij.llm.ledger import Pool
from kshitij.llm.types import Document
from kshitij.papers import pdf
from kshitij.papers.intake import Intake, Paper
from kshitij.papers.layout import SUBJECTS, Question
from kshitij.papers.store import PaperStore
from kshitij.papers.transcript import (
    LABELS,
    Chunk,
    DiagramOut,
    OptionOut,
    QuestionOut,
    SubjectDraft,
    Transcript,
    chunk,
    expected_list,
    smaller,
    transcript_rules,
)
from kshitij.resilience.errors import TimedOut
from kshitij.review.model import Draft
from kshitij.review.queue import ReviewQueue

KIND = "paper_subject"
BY = "build-loop"
BUDGET_S = 150.0  # per request: in-flight calls (up to ~2 min with a repair) end inside 300 s
PARALLEL = 4  # parts of a failed chunk read at once, per subject
Reads = dict[int, tuple[dict[str, Any], list[dict[str, Any]]]]  # number -> (entry, flags)
PARTIAL = "time budget reached; run again to continue (finished calls replay from the cache)"


class PdfTools(Protocol):
    """Poppler's page work (`kshitij.papers.pdf`); tests stand in for it without poppler."""

    def cut(self, pdf: bytes, first: int, last: int) -> bytes: ...
    def render(self, pdf: bytes, dpi: int = ...) -> list[pdf.Page]: ...
    def crop(self, pdf: bytes, page: int, box: list[int], width: int, height: int) -> bytes: ...


class TranscribeError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code = status, code


@dataclass(frozen=True)
class PageImage:
    page: int
    uri: str
    width: int
    height: int


@dataclass(frozen=True)
class Done:
    """A chunk's outcome, read now or recorded by an earlier request."""

    passed: bool
    attempts: int
    cost_usd: Decimal
    payload: dict[str, Any]
    violations: list[Violation]


@dataclass(frozen=True)
class ChunkRun:
    label: str
    numbers: list[int]
    first_page: int
    last_page: int
    passed: bool
    attempts: int
    cost_usd: Decimal


@dataclass
class SubjectRun:
    subject: str
    status: str  # staged | skipped | partial
    reason: str = ""
    item_id: str | None = None
    questions: int = 0
    flagged: int = 0
    failed: int = 0
    chunks: list[ChunkRun] = field(default_factory=list)

    @property
    def cost_usd(self) -> Decimal:
        return sum((c.cost_usd for c in self.chunks), Decimal(0))


class Capture:
    """Stands in for the review queue inside the loop: the transcriber stages one item per
    subject from all its chunks."""

    def __init__(self) -> None:
        self.draft: Draft | None = None

    async def pending(self, kind: str, entity_type: str, entity_id: str) -> bool:
        return False

    async def submit(self, draft: Draft) -> Any:
        self.draft = draft
        return None


def entity(paper_id: str, subject: str) -> str:
    return f"{paper_id}:{subject}"


def question_id(paper_id: str, number: int) -> str:
    return f"{paper_id}_Q{number:03d}"


def contract(paper: Paper, subject: str, c: Chunk, document: bytes) -> Contract:
    variables = {
        "subject": subject,
        "chunk": "Section A and Section B" if c.label == "all" else c.label,
        "first_page": str(c.first_page),
        "last_page": str(c.last_page),
        "expected": expected_list(c.questions),
    }
    source_ref = {
        "kind": "pages",
        "paper_id": paper.paper_id,
        "pages": list(range(c.first_page, c.last_page + 1)),
    }

    async def read(target: Target) -> Context:
        return Context(
            variables,
            source_ref,
            (f"paper:{paper.paper_id}",),
            (
                Document(
                    "application/pdf", document, f"{paper.sha256}:{c.first_page}-{c.last_page}"
                ),
            ),
        )

    return Contract(
        name="paper_transcribe",
        task="paper_transcribe",
        version="v1",
        tier="reason",
        schema=Transcript,
        entity_type="paper_chunk",
        review_kind=KIND,
        context=read,
        rules=transcript_rules(c),
        escalate_to=None,  # a failing chunk shrinks instead (doc 05 S3)
        thinking_level="low",  # doc 05 §3: low, measure before raising
        description="B12: one chunk of a subject's questions, read from its pages",
    )


class Transcriber:
    def __init__(
        self,
        pool: Pool,
        gateway: Gateway,
        queue: ReviewQueue,
        store: PaperStore,
        intake: Intake,
        tools: PdfTools = pdf,
        tracer: trace.Tracer | None = None,
        budget_s: float | None = BUDGET_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.tools = tools
        self.budget_s = budget_s
        self.clock = clock
        self.pool = pool
        self.gateway = gateway
        self.queue = queue
        self.store = store
        self.intake = intake
        self.tracer = tracer or trace.get_tracer("kshitij.papers")

    # --- the run ------------------------------------------------------------------------------

    async def transcribe(
        self, paper_id: str, subjects: list[str] | None = None, cap: Decimal | None = None
    ) -> list[SubjectRun]:
        layout = await self.intake.layout(paper_id)
        paper = layout.paper
        if paper.state != "valid":
            raise TranscribeError(
                409, "not_valid", f"paper {paper_id} is {paper.state}; only a valid paper is read"
            )
        unknown = sorted(set(subjects or []) - set(SUBJECTS))
        if unknown:
            raise TranscribeError(422, "unknown_subject", f"not subjects of a paper: {unknown}")
        states = await self.states(paper_id)
        source = await self.store.get(paper.storage_uri)
        pages = await self.pages(paper, source)
        run_id = f"transcribe:{paper_id}:{datetime.datetime.now(datetime.UTC):%Y%m%dT%H%M%S}"
        deadline = None if self.budget_s is None else self.clock() + self.budget_s

        async def one(subject: str) -> SubjectRun:
            state = states.get(subject, {}).get("state")
            if state in ("pending", "approved", "edited"):
                return SubjectRun(subject, "skipped", "approved" if state == "edited" else state)
            qs = [q for q in layout.questions if q.subject == subject]
            return await self._subject(
                paper, layout.questions, qs, source, pages, run_id, cap, deadline
            )

        with self.tracer.start_as_current_span("papers.transcribe") as span:
            span.set_attribute("kshitij.papers.paper_id", paper_id)
            picked = [s for s in SUBJECTS if subjects is None or s in subjects]
            return list(await asyncio.gather(*(one(s) for s in picked)))

    async def _subject(
        self,
        paper: Paper,
        everything: list[Question],
        questions: list[Question],
        source: bytes,
        pages: dict[int, PageImage],
        run_id: str,
        cap: Decimal | None,
        deadline: float | None,
    ) -> SubjectRun:
        run = SubjectRun(str(questions[0].subject), "staged", questions=len(questions))
        read, late = await self._read(
            paper, everything, questions, source, run, run_id, cap, deadline
        )
        if late:
            run.status, run.reason, run.failed = "partial", PARTIAL, 0
            return run
        out, flags = [], []
        for q in questions:
            got, extra = read.get(q.number, ({}, []))
            question, found = await self._question(paper, q, got, pages, source)
            out.append(question)
            flags += extra + found
        run.flagged = len({f["field"] for f in flags})
        run.item_id = str(await self._stage(paper, run, out, flags))
        return run

    async def _read(
        self,
        paper: Paper,
        everything: list[Question],
        questions: list[Question],
        source: bytes,
        run: SubjectRun,
        run_id: str,
        cap: Decimal | None,
        deadline: float | None,
    ) -> tuple[Reads, bool]:
        """Each question's entry and flags, and whether the time budget ran out first: the
        whole subject is read first; a failing chunk shrinks and its parts are read in its
        place, in parallel; one that cannot shrink is kept with its failures."""
        gate = asyncio.Semaphore(PARALLEL)
        fresh = [False]  # has this request made a call the cache did not answer?
        recorded = await self._recorded(paper.paper_id, run.subject)

        def late() -> bool:
            """Out of time, once this request has moved past what earlier ones read (so every
            request makes progress, even when replaying takes most of the budget)."""
            return fresh[0] and deadline is not None and self.clock() >= deadline

        async def read_chunk(c: Chunk) -> Done | None:
            """This chunk's outcome: as an earlier request of this transcription recorded it
            (free; a failed call is not in the result cache), else read now; None if out of
            time."""
            if (done := recorded.get(tuple(c.numbers))) is not None:
                return done
            async with gate:
                if late():
                    return None  # no new call; the next request picks it up
                document = await asyncio.to_thread(
                    self.tools.cut, source, c.first_page, c.last_page
                )
                try:
                    outcome, draft = await self._loop(paper, run.subject, c, document, run_id, cap)
                except TimedOut as exc:
                    if len(c.numbers) < 2:
                        raise  # one question the model cannot answer in time: an outage
                    fresh[0] = True
                    done = Done(False, 0, Decimal(0), {}, [Violation("timeout", "$", str(exc))])
                    await self._record(paper.paper_id, run.subject, c, run_id, done, [])
                    return done  # shrinks like any failed chunk (seen live 7 Dec)
                fresh[0] = fresh[0] or any(not a.cached for a in outcome.attempts)
            done = Done(
                outcome.status == "staged",
                len(outcome.attempts),
                outcome.cost_usd,
                draft.payload if draft else {},
                list(outcome.attempts[-1].violations) if outcome.attempts else [],
            )
            calls = [a.call_id for a in outcome.attempts if a.call_id is not None]
            await self._record(paper.paper_id, run.subject, c, run_id, done, calls)
            return done

        async def one(c: Chunk) -> tuple[list[ChunkRun], Reads, bool]:
            done_here = await read_chunk(c)
            if done_here is None:
                return [], {}, True
            passed, attempts, payload = done_here.passed, done_here.attempts, done_here.payload
            mine = ChunkRun(
                c.label, c.numbers, c.first_page, c.last_page, passed, attempts, done_here.cost_usd
            )
            if passed:
                retried = c.label != "all" or attempts > 1
                note = f"read in chunk '{c.label}' after a failed attempt"
                return (
                    [mine],
                    {
                        q["question_number"]: (q, [_flag("retried", q["question_number"], note)])
                        if retried
                        else (q, [])
                        for q in payload["questions"]
                    },
                    False,
                )
            parts = smaller(c, everything, paper.pages)
            if parts:
                done = await asyncio.gather(*(one(p) for p in parts))
                chunks: list[ChunkRun] = [mine]
                read: Reads = {}
                for part_chunks, part_read, _ in done:  # in question order, whatever finished first
                    chunks += part_chunks
                    read |= part_read
                return chunks, read, any(stopped for *_, stopped in done)
            run.failed += len(c.questions)
            failed: Reads = {}
            for n in c.numbers:
                found = next((q for q in _entries(payload) if q.get("question_number") == n), None)
                failed[n] = (found or {}, _failure_flags(n, done_here.violations))
            return [mine], failed, False

        chunks, read, stopped = await one(chunk("all", questions, everything, paper.pages))
        run.chunks.extend(chunks)
        return read, stopped

    async def _recorded(self, paper_id: str, subject: str) -> dict[tuple[int, ...], Done]:
        """Each chunk this subject's current transcription has already read, newest record
        per set of questions, at no cost. Records from before the subject's latest review
        item (a rejected subject being read again) are not reused."""
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT DISTINCT ON (numbers) numbers, passed, attempts, output, violations "
                    "FROM source.transcriptions WHERE paper_id = %s AND subject = %s "
                    "AND created_at > coalesce((SELECT max(created_at) FROM review_items "
                    "WHERE kind = %s AND entity_id = %s), '-infinity') "
                    "ORDER BY numbers, transcription_id DESC",
                    (paper_id, subject, KIND, entity(paper_id, subject)),
                )
            ).fetchall()
        return {
            tuple(r[0]): Done(
                bool(r[1]),
                int(r[2]),
                Decimal(0),
                dict(r[3]),
                [Violation(v["rule"], v["field"], v["message"]) for v in r[4]],
            )
            for r in rows
        }

    async def _stage(
        self, paper: Paper, run: SubjectRun, out: list[QuestionOut], flags: list[dict[str, Any]]
    ) -> Any:
        first, last = out[0].page, max(c.last_page for c in run.chunks)
        draft = SubjectDraft(
            paper_id=paper.paper_id,
            subject=run.subject,
            first_page=first,
            last_page=last,
            questions=out,
        )
        return await self.queue.submit(
            Draft(
                kind=KIND,
                subject=run.subject,
                entity_type="paper_subject",
                entity_id=entity(paper.paper_id, run.subject),
                payload=draft.model_dump(mode="json"),
                submitted_by=BY,
                source_ref={
                    "kind": "pages",
                    "title": f"{paper.question_paper_name}: {run.subject}, pages {first}-{last}",
                    "paper_id": paper.paper_id,
                    "pages": list(range(first, last + 1)),
                },
                flags=tuple(flags),
            )
        )

    async def _loop(
        self,
        paper: Paper,
        subject: str,
        c: Chunk,
        document: bytes,
        run_id: str,
        cap: Decimal | None,
    ) -> tuple[Outcome, Draft | None]:
        capture = Capture()
        loop = BuildLoop(self.gateway, self.gateway.ledger, capture)
        target = Target(entity_id=f"{entity(paper.paper_id, subject)}:{c.label}", subject=subject)
        outcome = await loop.run(contract(paper, subject, c, document), target, run_id, cap)
        return outcome, capture.draft

    async def _question(
        self,
        paper: Paper,
        q: Question,
        got: dict[str, Any],
        pages: dict[int, PageImage],
        source: bytes,
    ) -> tuple[QuestionOut, list[dict[str, Any]]]:
        """One layout question with what was read for it: NTA ids from the layout, text from
        the model, diagrams cropped, and every reason to look again as a flag."""
        flags = []
        texts = [str(o) for o in got.get("options") or []]
        texts = (texts + [""] * len(q.option_ids))[: len(q.option_ids)]
        uncertain = bool(got.get("uncertain", not got))  # nothing read counts as uncertain
        has_diagram = bool(got.get("has_diagram", False))
        note = str(got.get("diagram_note") or "")
        if uncertain and got:
            flags.append(_flag("uncertain", q.number, "the model marked part of it hard to read"))
        boxes = got.get("diagrams") or []
        diagrams, refused = await self._diagrams(paper, q.number, boxes, pages, source)
        if has_diagram:
            flags.append(_flag("diagram", q.number, note or "has a diagram"))
        if refused or (has_diagram and not diagrams):
            message = "no usable diagram box: the page image stands in"
            flags.append(_flag("diagram_box", q.number, message))
        options = [
            OptionOut(label=LABELS[i], source_option_id=oid, text=texts[i])  # type: ignore[arg-type]
            for i, oid in enumerate(q.option_ids)
        ]
        question = QuestionOut(
            number=q.number,
            source_question_id=q.source_question_id,
            question_type=q.question_type,
            section=str(q.section),
            page=q.page,
            question_text=str(got.get("question_text") or ""),
            options=options,
            has_diagram=has_diagram,
            diagram_note=note,
            diagrams=diagrams,
            uncertain=uncertain,
        )
        return question, flags

    async def _diagrams(
        self,
        paper: Paper,
        number: int,
        boxes: list[dict[str, Any]],
        pages: dict[int, PageImage],
        source: bytes,
    ) -> tuple[list[DiagramOut], int]:
        """Crop each box the model gave; a box off its page, or on a page it was not sent,
        is refused (counted) and the page image stands in."""
        out, refused = [], 0
        for i, d in enumerate(boxes, 1):
            page = pages.get(int(d.get("page", 0)))
            if page is None:
                refused += 1
                continue
            try:
                png = await asyncio.to_thread(
                    self.tools.crop, source, page.page, list(d["box"]), page.width, page.height
                )
            except (pdf.PdfError, KeyError, TypeError, ValueError):
                refused += 1
                continue
            key = f"diagrams/{paper.sha256}/{number:03d}-{i}.png"
            uri = await self.store.put(key, png, "image/png")
            out.append(DiagramOut(page=page.page, box=list(d["box"]), uri=uri))
        return out, refused

    async def _record(
        self,
        paper_id: str,
        subject: str,
        c: Chunk,
        run_id: str,
        done: Done,
        calls: list[UUID],
    ) -> None:
        violations = [
            {"rule": v.rule, "field": v.field, "message": v.message} for v in done.violations
        ]
        async with self.pool.connection() as conn:
            await conn.execute(
                "INSERT INTO source.transcriptions (paper_id, subject, chunk, numbers, "
                "first_page, last_page, run_id, passed, attempts, cost_usd, call_ids, output, "
                "violations) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    paper_id,
                    subject,
                    c.label,
                    c.numbers,
                    c.first_page,
                    c.last_page,
                    run_id,
                    done.passed,
                    done.attempts,
                    done.cost_usd,
                    calls,
                    json.dumps(done.payload),
                    json.dumps(violations),
                ),
            )

    # --- pages --------------------------------------------------------------------------------

    async def pages(self, paper: Paper, source: bytes | None = None) -> dict[int, PageImage]:
        """Every page rendered once and kept (`paper_pages`); later runs reuse them."""
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT page, storage_uri, width, height FROM paper_pages "
                    "WHERE paper_id = %s ORDER BY page",
                    (paper.paper_id,),
                )
            ).fetchall()
        if len(rows) == paper.pages:
            return {r[0]: PageImage(*r) for r in rows}
        data = source if source is not None else await self.store.get(paper.storage_uri)
        rendered = await asyncio.to_thread(self.tools.render, data)
        out: dict[int, PageImage] = {}
        for r in rendered:
            uri = await self.store.put(f"pages/{paper.sha256}/{r.page:03d}.png", r.png, "image/png")
            out[r.page] = PageImage(r.page, uri, r.width, r.height)
        async with self.pool.connection() as conn:
            for p in out.values():
                await conn.execute(
                    "INSERT INTO paper_pages (paper_id, page, storage_uri, width, height) "
                    "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (paper_id, page) DO NOTHING",
                    (paper.paper_id, p.page, p.uri, p.width, p.height),
                )
        return out

    async def page(self, paper_id: str, page: int) -> bytes:
        paper = await self.intake.get(paper_id)
        found = (await self.pages(paper)).get(page)
        if found is None:
            raise TranscribeError(404, "not_found", f"paper {paper_id} has no page {page}")
        return await self.store.get(found.uri)

    # --- state --------------------------------------------------------------------------------

    async def states(self, paper_id: str) -> dict[str, dict[str, Any]]:
        """Each subject's latest review item: its state, id and flag count."""
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT DISTINCT ON (entity_id) entity_id, state, item_id::text, "
                    "jsonb_array_length(flags) FROM review_items "
                    "WHERE kind = %s AND entity_type = 'paper_subject' AND entity_id LIKE %s "
                    "ORDER BY entity_id, created_at DESC",
                    (KIND, f"{paper_id}:%"),
                )
            ).fetchall()
        return {
            str(r[0]).split(":", 1)[1]: {"state": r[1], "item_id": r[2], "flags": r[3]}
            for r in rows
        }


def _flag(code: str, number: int, message: str) -> dict[str, Any]:
    return {"code": code, "field": f"questions[{number}]", "message": message}


def _entries(payload: dict[str, Any]) -> list[dict[str, Any]]:
    found = payload.get("questions")
    return [q for q in found if isinstance(q, dict)] if isinstance(found, list) else []


def _failure_flags(number: int, violations: list[Violation]) -> list[dict[str, Any]]:
    """The last attempt's failures that concern question `number` (or the whole chunk)."""
    mine = [
        v
        for v in violations
        if v.field.startswith(f"questions[{number}]") or v.field in ("$", "questions")
    ]
    if not mine:
        return [_flag("failed", number, "its chunk failed on another question; read it again")]
    return [_flag(v.rule, number, f"not transcribed: {v.text()}") for v in mine]
