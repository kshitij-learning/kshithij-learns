"""Practice, answers and report cards over HTTP (baseline §4.2, §12; B30).

GET /v1/practice/next, POST /v1/answers and GET /v1/reports/{answer_id}: students only, and
only their own rows (row-level security, decision 1). Content comes from the live version of
each chapter (B48) and is named in X-Content-Version on every response. No model is called on
this path (§4.1).
"""

from typing import Annotated, Any
from uuid import UUID

import psycopg
from fastapi import APIRouter, Depends, Header, Query, Request, Response
from opentelemetry import trace

from kshitij.content.live import Live, LiveVersions
from kshitij.kernel.auth import Principal, require_roles
from kshitij.kernel.db import runtime_transaction
from kshitij.kernel.errors import ApiError
from kshitij.practice import gap_store, store
from kshitij.practice.content import Conn, ContentCache, Question, StoredCard
from kshitij.practice.marking import AnswerShapeError, mark
from kshitij.practice.models import AnswerIn, AnswerOut, NextOut, QuestionOut
from kshitij.resilience import IdempotencyConflict
from kshitij.resilience.idempotency import Idempotency, fingerprint

router = APIRouter(prefix="/v1", tags=["practice"])
Student = Annotated[Principal, Depends(require_roles("student"))]
ConceptQuery = Annotated[str, Query(pattern=r"^[A-Z][A-Z0-9_.]{2,80}$")]


def student_id(principal: Principal) -> UUID:
    if principal.student_id is None:
        raise ApiError(403, "no_student_profile", "This account has no student profile.")
    return principal.student_id


async def live_chapters(request: Request) -> Live:
    """The live version of every chapter that has one (B48)."""
    held: LiveVersions = request.app.state.live
    found = await held.current()
    if not found.by_chapter:
        raise ApiError(503, "no_content", "No chapter is live on this service.")
    return found


async def live(request: Request) -> tuple[str, ...]:
    return (await live_chapters(request)).versions


def content(request: Request) -> ContentCache:
    return request.app.state.content  # type: ignore[no-any-return]


def note(card: StoredCard | None = None, cache_hit: bool | None = None) -> None:
    """What §15.9 asks B30 to record on the request's span: card id and cache hit."""
    span = trace.get_current_span()
    if card is not None:
        span.set_attribute("kshitij.card_id", str(card.card_id))
        span.set_attribute("kshitij.card_type", card.card.card_type)
    if cache_hit is not None:
        span.set_attribute("kshitij.content_cache_hit", cache_hit)


def not_served(question_id: str, *versions: str) -> ApiError:
    where = ", ".join(versions)
    return ApiError(404, "not_found", f"Question {question_id} is not served in {where}.")


@router.get("/practice/next", response_model=NextOut)
async def next_question(
    request: Request, response: Response, principal: Student, concept_id: ConceptQuery
) -> NextOut:
    """The next question under a topic: one the student has not practised yet, else the one
    practised longest ago. Only covered questions are served (decision 4)."""
    sid, versions = student_id(principal), await live(request)
    async with runtime_transaction(request.app.state.pool, sid) as conn:
        questions = await content(request).covered_in(conn, versions, concept_id)
        if questions is None:
            raise ApiError(404, "not_found", f"No concept {concept_id}.")
        if not questions:
            raise ApiError(404, "no_questions", f"No questions to practise under {concept_id}.")
        seen = await store.last_practised(conn, sid, [q.question_id for _, q in questions])
    unseen = [found for found in questions if found[1].question_id not in seen]
    version, pick = (
        unseen[0] if unseen else min(questions, key=lambda found: seen[found[1].question_id])
    )
    response.headers["X-Content-Version"] = version
    return NextOut(
        question=QuestionOut.of(pick),
        seen_before=pick.question_id in seen,
        questions_in_topic=len(questions),
    )


async def _submit(
    request: Request, sid: UUID, versions: tuple[str, ...], body: AnswerIn
) -> AnswerOut:
    async with runtime_transaction(request.app.state.pool, sid) as conn:
        if body.chapter_test_id is not None:
            test = await store.get_test(conn, body.chapter_test_id)
            if test is None:
                raise ApiError(404, "not_found", f"No chapter test {body.chapter_test_id}.")
            if test.finished_at is not None:
                raise ApiError(409, "test_finished", "This chapter test is finished.")
            if body.question_id not in test.question_ids:
                raise ApiError(422, "not_in_test", f"{body.question_id} is not in this test.")
            versions = (test.content_version,)  # a test is answered against its own version
        found = await content(request).find(conn, versions, body.question_id)
        if found is None:
            raise not_served(body.question_id, *versions)
        version, question, hit = found
        try:
            marked = mark(question, body.option_label, body.numeric_answer)
        except AnswerShapeError as exc:
            raise ApiError(422, "invalid_answer", str(exc)) from exc
        try:
            row = await store.insert_answer(
                conn, sid, question.question_id, marked, version, body.chapter_test_id
            )
        except psycopg.errors.UniqueViolation as exc:
            raise ApiError(409, "already_answered", "This test question is answered.") from exc
        except psycopg.errors.RaiseException as exc:  # the test closed under us
            raise ApiError(409, "test_finished", "This chapter test is finished.") from exc
        if body.chapter_test_id is None:  # a test's answers count when it is finished
            await gap_store.record_answer(
                conn, content(request), sid, row.answer_id, version, question, marked.card
            )
    note(marked.card, hit)
    return AnswerOut.of(row, question, reveal=body.chapter_test_id is None)


@router.post("/answers", response_model=AnswerOut, status_code=201)
async def submit_answer(
    body: AnswerIn,
    request: Request,
    response: Response,
    principal: Student,
    idempotency_key: Annotated[str, Header(min_length=1, max_length=200)],
) -> AnswerOut:
    """Mark an answer and return its card: a wrong answer always gets one (misconception,
    execution slip or concept fallback), a right one none. The student's gap profile is
    updated in the same transaction. In a chapter test the mark and the card are withheld,
    and the gap profile left alone, until the test is finished."""
    sid, versions = student_id(principal), await live(request)

    async def run() -> dict[str, Any]:
        return (await _submit(request, sid, versions, body)).model_dump(mode="json")

    idempotency: Idempotency = request.app.state.idempotency
    try:
        value = await idempotency.run(
            f"{principal.user_id}:POST /v1/answers:{idempotency_key}",
            fingerprint(body.model_dump(mode="json")),
            run,
        )
    except IdempotencyConflict as exc:
        raise ApiError(409, "idempotency_conflict", str(exc)) from exc
    out = AnswerOut.model_validate(value)
    response.headers["X-Content-Version"] = out.content_version
    return out


async def revealed(request: Request, conn: Conn, row: store.AnswerRow) -> tuple[Question, bool]:
    question, hit = await content(request).question(conn, row.content_version, row.question_id)
    if question is None:
        raise not_served(row.question_id, row.content_version)
    return question, hit


@router.get("/reports/{answer_id}", response_model=AnswerOut)
async def report(
    answer_id: int, request: Request, response: Response, principal: Student
) -> AnswerOut:
    """The card shown for one of the student's own answers. Another student's answer reads as
    not found."""
    sid = student_id(principal)
    async with runtime_transaction(request.app.state.pool, sid) as conn:
        row = await store.answer(conn, answer_id)
        if row is None:
            raise ApiError(404, "not_found", f"No answer {answer_id}.")
        if row.chapter_test_id is not None:
            test = await store.get_test(conn, row.chapter_test_id)
            if test is not None and test.finished_at is None:
                raise ApiError(409, "test_not_finished", "Finish the chapter test to see cards.")
        question, hit = await revealed(request, conn, row)
    out = AnswerOut.of(row, question, reveal=True)
    note(question.card(row.card_id), hit)
    response.headers["X-Content-Version"] = row.content_version
    return out
