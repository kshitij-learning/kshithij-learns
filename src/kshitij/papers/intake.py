"""Paper intake (baseline §15.5 B11): upload, layout parse and structure validation.

`upload` reads page 1 for the exam, date and shift, refuses a file already uploaded (same
SHA-256) and a shift already uploaded as another file, stores the PDF and records the paper.
`parse` reads the stored PDF's text layer and replaces the paper's layout; running it again
gives the same rows. `validate` checks the stored layout and marks the paper `valid` or
`invalid`, naming every problem. None of it calls a model.

States: uploaded → parsed → valid | invalid. Parsing again returns a paper to `parsed`.
"""

import asyncio
import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import psycopg
from opentelemetry import trace

from kshitij.explain.window import decode_cursor, encode_cursor
from kshitij.llm.ledger import Pool
from kshitij.papers import layout
from kshitij.papers.layout import Issue, LayoutError, Question
from kshitij.papers.store import PaperStore

Extractor = Callable[[bytes], list[str]]

PAPER_COLUMNS = (
    "paper_id, exam_type, year, session, question_paper_name, filename, size_bytes, "
    "source_file_hash, pages, storage_uri, state, issues, uploaded_by, ingested_at, "
    "parsed_at, validated_at"
)


IMPORT_MAX_BYTES = 25 * 1024 * 1024


class PaperNotFound(Exception):
    pass


class Duplicate(Exception):
    def __init__(self, code: str, paper_id: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.paper_id = paper_id
        self.message = message


class NotParsed(Exception):
    pass


@dataclass(frozen=True)
class Paper:
    paper_id: str
    exam_type: str
    year: int
    session: str
    question_paper_name: str
    filename: str
    size_bytes: int
    sha256: str
    pages: int
    storage_uri: str
    state: str
    issues: list[Issue]
    uploaded_by: str
    ingested_at: datetime
    parsed_at: datetime | None
    validated_at: datetime | None

    @classmethod
    def of(cls, row: tuple[Any, ...]) -> "Paper":
        values = list(row)
        values[11] = [Issue(i["code"], i["message"]) for i in values[11]]
        return cls(*values)


@dataclass(frozen=True)
class PaperLayout:
    paper: Paper
    questions: list[Question]


class Intake:
    def __init__(
        self,
        pool: Pool,
        store: PaperStore,
        extract: Extractor = layout.extract,
        tracer: trace.Tracer | None = None,
    ) -> None:
        self.pool = pool
        self.store = store
        self.extract = extract
        self.tracer = tracer or trace.get_tracer("kshitij.papers")

    async def upload(self, pdf: bytes, filename: str, uploaded_by: str) -> Paper:
        with self.tracer.start_as_current_span("papers.upload") as span:
            sha = hashlib.sha256(pdf).hexdigest()
            span.set_attribute("paper.sha256", sha)
            await self._refuse_same_file(sha)
            pages = await asyncio.to_thread(self.extract, pdf)
            if not pages:
                raise LayoutError("unreadable_pdf", "the PDF has no pages")
            head = layout.header(pages[0])
            span.set_attribute("paper.id", head.paper_id)
            await self._refuse_duplicates(sha, head)
            uri = await self.store.put(f"papers/{sha}.pdf", pdf)
            try:
                async with self.pool.connection() as conn:
                    row = await (
                        await conn.execute(
                            "INSERT INTO papers (paper_id, exam_type, year, session, "  # noqa: S608 - fixed columns
                            "source_format, source_file_hash, question_paper_name, filename, "
                            "size_bytes, pages, storage_uri, uploaded_by) "
                            "VALUES (%s, %s, %s, %s, 'nta_text', %s, %s, %s, %s, %s, %s, %s) "
                            f"RETURNING {PAPER_COLUMNS}",
                            (
                                head.paper_id,
                                head.exam_type,
                                head.year,
                                head.session,
                                sha,
                                head.question_paper_name,
                                filename,
                                len(pdf),
                                len(pages),
                                uri,
                                uploaded_by,
                            ),
                        )
                    ).fetchone()
            except psycopg.errors.UniqueViolation:  # a concurrent upload won the race
                await self._refuse_duplicates(sha, head)
                raise
            assert row is not None  # noqa: S101  # RETURNING always yields the row
            return Paper.of(row)

    async def import_from(self, uri: str, uploaded_by: str) -> tuple[Paper, bool]:
        """A paper already in the store (B12: copied there with `gcloud storage cp`, since
        Cloud Run takes no uploads from the CLI); the same file imported again returns the
        paper it became. (the paper, whether it is new)"""
        if not uri.lower().endswith(".pdf"):
            raise LayoutError("not_pdf", "only a .pdf object is imported")
        try:
            data = await self.store.get(uri)
        except ValueError as exc:
            raise LayoutError("not_in_store", str(exc)) from exc
        except FileNotFoundError as exc:
            raise PaperNotFound(uri) from exc
        if len(data) > IMPORT_MAX_BYTES:
            raise LayoutError("too_large", f"a paper may be at most {IMPORT_MAX_BYTES // 2**20} MB")
        try:
            return await self.upload(data, uri.rsplit("/", 1)[-1], uploaded_by), True
        except Duplicate as exc:
            if exc.code != "duplicate_file":
                raise
            return await self.get(exc.paper_id), False

    async def _refuse_same_file(self, sha: str) -> None:
        async with self.pool.connection() as conn:
            same_file = await (
                await conn.execute(
                    "SELECT paper_id FROM papers WHERE source_file_hash = %s", (sha,)
                )
            ).fetchone()
        if same_file:
            raise Duplicate(
                "duplicate_file", same_file[0], f"this file was already uploaded as {same_file[0]}"
            )

    async def _refuse_duplicates(self, sha: str, head: layout.Header) -> None:
        await self._refuse_same_file(sha)
        async with self.pool.connection() as conn:
            same_session = await (
                await conn.execute(
                    "SELECT paper_id FROM papers "
                    "WHERE exam_type = %s AND year = %s AND session = %s",
                    (head.exam_type, head.year, head.session),
                )
            ).fetchone()
            same_id = await (
                await conn.execute(
                    "SELECT paper_id FROM papers WHERE paper_id = %s", (head.paper_id,)
                )
            ).fetchone()
        found = same_session or same_id
        if found:
            raise Duplicate(
                "duplicate_session",
                found[0],
                f"{head.session} was already uploaded, as {found[0]}, from a different file",
            )

    async def parse(self, paper_id: str) -> PaperLayout:
        with self.tracer.start_as_current_span("papers.parse") as span:
            span.set_attribute("paper.id", paper_id)
            paper = await self.get(paper_id)
            pdf = await self.store.get(paper.storage_uri)
            questions = layout.parse(await asyncio.to_thread(self.extract, pdf))
            span.set_attribute("paper.questions", len(questions))
            async with self.pool.connection() as conn, conn.transaction():
                await conn.execute(
                    "SELECT 1 FROM papers WHERE paper_id = %s FOR UPDATE", (paper_id,)
                )
                await conn.execute("DELETE FROM paper_questions WHERE paper_id = %s", (paper_id,))
                async with conn.cursor() as cur:
                    await cur.executemany(
                        "INSERT INTO paper_questions (paper_id, position, number, "
                        "source_question_id, question_type, subject, section, page) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                        [
                            (
                                paper_id,
                                q.position,
                                q.number,
                                q.source_question_id,
                                q.question_type,
                                q.subject,
                                q.section,
                                q.page,
                            )
                            for q in questions
                        ],
                    )
                    await cur.executemany(
                        "INSERT INTO paper_question_options (paper_id, position, option_index, "
                        "source_option_id) VALUES (%s, %s, %s, %s)",
                        [
                            (paper_id, q.position, index, option)
                            for q in questions
                            for index, option in enumerate(q.option_ids, start=1)
                        ],
                    )
                await conn.execute(
                    "UPDATE papers SET state = 'parsed', issues = '[]', parsed_at = now(), "
                    "validated_at = NULL WHERE paper_id = %s",
                    (paper_id,),
                )
            return await self.layout(paper_id)

    async def validate(self, paper_id: str) -> PaperLayout:
        with self.tracer.start_as_current_span("papers.validate") as span:
            span.set_attribute("paper.id", paper_id)
            found = await self.layout(paper_id)
            if found.paper.state == "uploaded":
                raise NotParsed(f"{paper_id} has not been parsed yet")
            issues = layout.check(found.questions)
            span.set_attribute("paper.issues", len(issues))
            async with self.pool.connection() as conn:
                await conn.execute(
                    "UPDATE papers SET state = %s, issues = %s, validated_at = now() "
                    "WHERE paper_id = %s",
                    (
                        "invalid" if issues else "valid",
                        json.dumps([{"code": i.code, "message": i.message} for i in issues]),
                        paper_id,
                    ),
                )
            return await self.layout(paper_id)

    async def get(self, paper_id: str) -> Paper:
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute(
                    f"SELECT {PAPER_COLUMNS} FROM papers WHERE paper_id = %s "  # noqa: S608 - fixed columns
                    "AND storage_uri IS NOT NULL",
                    (paper_id,),
                )
            ).fetchone()
        if row is None:
            raise PaperNotFound(paper_id)
        return Paper.of(row)

    async def layout(self, paper_id: str) -> PaperLayout:
        paper = await self.get(paper_id)
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT q.position, q.number, q.source_question_id, q.question_type, "
                    "q.subject, q.section, q.page, "
                    "coalesce(array_agg(o.source_option_id ORDER BY o.option_index) "
                    "FILTER (WHERE o.source_option_id IS NOT NULL), '{}') "
                    "FROM paper_questions q LEFT JOIN paper_question_options o "
                    "USING (paper_id, position) WHERE q.paper_id = %s "
                    "GROUP BY q.paper_id, q.position ORDER BY q.position",
                    (paper_id,),
                )
            ).fetchall()
        return PaperLayout(
            paper,
            [
                Question(
                    position=r[0],
                    number=r[1],
                    source_question_id=r[2],
                    question_type=r[3],
                    subject=r[4],
                    section=r[5],
                    page=r[6],
                    option_ids=list(r[7]),
                )
                for r in rows
            ],
        )

    async def counts(self, paper_ids: list[str]) -> dict[str, dict[tuple[str | None, str], int]]:
        """Questions per paper by subject and type."""
        if not paper_ids:
            return {}
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT paper_id, subject, question_type, count(*) FROM paper_questions "
                    "WHERE paper_id = ANY(%s) GROUP BY paper_id, subject, question_type",
                    (paper_ids,),
                )
            ).fetchall()
        out: dict[str, dict[tuple[str | None, str], int]] = {p: {} for p in paper_ids}
        for paper_id, subject, kind, n in rows:
            out[paper_id][(subject, kind)] = n
        return out

    async def papers(self, limit: int, cursor: str | None) -> tuple[list[Paper], str | None]:
        after = decode_cursor(cursor)
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    f"SELECT {PAPER_COLUMNS} FROM papers WHERE storage_uri IS NOT NULL "  # noqa: S608 - fixed columns
                    "AND paper_id > %s ORDER BY paper_id LIMIT %s",
                    ((after or {}).get("id", ""), limit + 1),
                )
            ).fetchall()
        found = [Paper.of(r) for r in rows[:limit]]
        more = len(rows) > limit
        return found, encode_cursor({"id": found[-1].paper_id}) if more and found else None
