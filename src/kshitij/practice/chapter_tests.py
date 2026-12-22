"""The chapter test over HTTP (baseline §3, §12 v0.16; B30 decision 3).

POST /v1/chapter-tests draws up to `size` questions, in random order, from the covered
questions under one chapter in its live version, which the test keeps to the end. Answers go
to POST /v1/answers with the test's id; their marks and cards are
withheld until POST .../finish. A student sees only their own tests.
"""

import random
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Request, Response

from kshitij.kernel.db import runtime_transaction
from kshitij.kernel.errors import ApiError
from kshitij.practice import gap_store, store
from kshitij.practice.api import Student, content, live_chapters, student_id
from kshitij.practice.content import Question
from kshitij.practice.models import (
    AnswerOut,
    ChapterTestIn,
    ChapterTestOut,
    QuestionOut,
    ResultOut,
    TestQuestionOut,
)
from kshitij.resilience import IdempotencyConflict
from kshitij.resilience.idempotency import Idempotency, fingerprint

router = APIRouter(prefix="/v1/chapter-tests", tags=["practice"])
DRAW = random.SystemRandom()


async def _create(
    request: Request, sid: UUID, versions: tuple[str, ...], body: ChapterTestIn
) -> str:
    async with runtime_transaction(request.app.state.pool, sid) as conn:
        questions = await content(request).covered_in(conn, versions, body.chapter_id)
        if questions is None:
            raise ApiError(404, "not_found", f"No concept {body.chapter_id}.")
        if not questions:
            raise ApiError(422, "no_questions", f"No covered questions under {body.chapter_id}.")
        version = questions[0][0]
        if any(v != version for v, _ in questions):  # a subject: a test holds one version (B48)
            raise ApiError(422, "several_chapters", f"{body.chapter_id} is more than one chapter.")
        drawn = DRAW.sample(questions, min(body.size, len(questions)))
        test_id = await store.create_test(
            conn, sid, body.chapter_id, version, [q.question_id for _, q in drawn]
        )
    return str(test_id)


async def _view(request: Request, sid: UUID, test_id: UUID, *, finish: bool) -> ChapterTestOut:
    cache = content(request)
    async with runtime_transaction(request.app.state.pool, sid) as conn:
        test = await store.get_test(conn, test_id, lock=finish)
        if test is None:
            raise ApiError(404, "not_found", f"No chapter test {test_id}.")
        closing = finish and test.finished_at is None
        if closing:
            await store.finish(conn, test_id)
            test = await store.get_test(conn, test_id)
            assert test is not None  # noqa: S101 - just updated under lock
        answers = await store.answers_of_test(conn, test_id)
        questions: dict[str, Question] = {}
        for qid in test.question_ids:
            question, _ = await cache.question(conn, test.content_version, qid)
            if question is None:
                raise ApiError(404, "not_found", f"{qid} is no longer served.")
            questions[qid] = question
        if closing:  # the answers reach the gap profile once, when the test closes
            for a in answers:
                q = questions[a.question_id]
                await gap_store.record_answer(
                    conn, cache, sid, a.answer_id, test.content_version, q, q.card(a.card_id)
                )
    reveal = test.finished_at is not None
    answered = {a.question_id for a in answers}
    return ChapterTestOut(
        test_id=test.test_id,
        chapter_id=test.chapter_id,
        content_version=test.content_version,
        created_at=test.created_at,
        finished_at=test.finished_at,
        questions=[
            TestQuestionOut(
                position=position,
                question=QuestionOut.of(questions[qid]),
                answered=qid in answered,
            )
            for position, qid in enumerate(test.question_ids, start=1)
        ],
        answers=[AnswerOut.of(a, questions[a.question_id], reveal=reveal) for a in answers],
        result=ResultOut(
            total=len(test.question_ids),
            answered=len(answers),
            correct=sum(a.is_correct for a in answers),
        )
        if reveal
        else None,
    )


@router.post("", response_model=ChapterTestOut, status_code=201)
async def start_test(
    body: ChapterTestIn,
    request: Request,
    response: Response,
    principal: Student,
    idempotency_key: Annotated[str | None, Header(max_length=200)] = None,
) -> ChapterTestOut:
    """Start a chapter test. Only covered questions are drawn, so every wrong answer has a
    card; a chapter with fewer covered questions than `size` gives a shorter test."""
    sid, live = student_id(principal), await live_chapters(request)
    # The chapter's own version, where the id is a live chapter; else every live one.
    own = live.by_chapter.get(body.chapter_id)
    versions = (own,) if own else live.versions

    async def run() -> str:
        return await _create(request, sid, versions, body)

    if idempotency_key is None:
        test_id = await run()
    else:
        idempotency: Idempotency = request.app.state.idempotency
        try:
            test_id = await idempotency.run(
                f"{principal.user_id}:POST /v1/chapter-tests:{idempotency_key}",
                fingerprint(body.model_dump(mode="json")),
                run,
            )
        except IdempotencyConflict as exc:
            raise ApiError(409, "idempotency_conflict", str(exc)) from exc
    out = await _view(request, sid, UUID(test_id), finish=False)
    response.headers["X-Content-Version"] = out.content_version
    return out


@router.get("/{test_id}", response_model=ChapterTestOut)
async def get_test(
    test_id: UUID, request: Request, response: Response, principal: Student
) -> ChapterTestOut:
    """The test, which questions are answered and, once finished, the score and every card."""
    out = await _view(request, student_id(principal), test_id, finish=False)
    response.headers["X-Content-Version"] = out.content_version
    return out


@router.post("/{test_id}/finish", response_model=ChapterTestOut)
async def finish_test(
    test_id: UUID, request: Request, response: Response, principal: Student
) -> ChapterTestOut:
    """Close the test and reveal its marks and cards; its answers then update the gap
    profile. Finishing twice changes nothing."""
    out = await _view(request, student_id(principal), test_id, finish=True)
    response.headers["X-Content-Version"] = out.content_version
    return out
