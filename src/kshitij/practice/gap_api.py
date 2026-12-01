"""Probes and the gap profile over HTTP (baseline §12; B31).

POST /v1/probes/{probe_id}/answer answers the 30-second probe on a wrong answer's card and
updates the gap profile; GET /v1/me/gaps reads the profile with the evidence behind it.
Students only, and only their own rows (row-level security). No model is called.
"""

from typing import Annotated, Any
from uuid import UUID

import psycopg
from fastapi import APIRouter, Header, Query, Request

from kshitij.content.cards import Probe
from kshitij.kernel.db import runtime_transaction
from kshitij.kernel.errors import ApiError
from kshitij.practice import gap_store, store
from kshitij.practice.api import Student, content, revealed, student_id
from kshitij.practice.models import GapOut, GapsOut, ProbeAnswerIn, ProbeAnswerOut
from kshitij.resilience import IdempotencyConflict
from kshitij.resilience.idempotency import Idempotency, fingerprint

router = APIRouter(prefix="/v1", tags=["gaps"])
ConceptList = Annotated[
    list[str] | None, Query(max_length=50, description="Only these concepts (repeatable).")
]


async def _answer_probe(
    request: Request, sid: UUID, probe_id: int, body: ProbeAnswerIn
) -> ProbeAnswerOut:
    cache = content(request)
    async with runtime_transaction(request.app.state.pool, sid) as conn:
        row = await store.answer(conn, body.answer_id)
        if row is None:
            raise ApiError(404, "not_found", f"No answer {body.answer_id}.")
        if row.chapter_test_id is not None:
            test = await store.get_test(conn, row.chapter_test_id)
            if test is not None and test.finished_at is None:
                raise ApiError(409, "test_not_finished", "Finish the chapter test first.")
        question, _ = await revealed(request, conn, row)
        stored = question.card(row.card_id)
        probe: Probe | None = getattr(stored.card, "probe", None) if stored else None
        if probe is None or probe.probe_id != probe_id:
            raise ApiError(404, "not_found", f"Answer {row.answer_id} has no probe {probe_id}.")
        if body.option_label not in {o.label for o in probe.options}:
            raise ApiError(422, "invalid_answer", f"Probe {probe_id} has no option.")
        correct = body.option_label == probe.correct_label
        try:
            probe_answer_id, at = await gap_store.insert_probe_answer(
                conn, sid, row.answer_id, probe_id, body.option_label, correct
            )
        except psycopg.errors.UniqueViolation as exc:
            raise ApiError(409, "already_answered", "This probe is answered.") from exc
        found = await gap_store.changes(
            conn,
            cache,
            row.content_version,
            question,
            "probe_right" if correct else "probe_wrong",
            probe.misconception_id,
        )
        await gap_store.apply(conn, sid, row.answer_id, found, probe_answer_id)
        moved = await gap_store.profile(conn, sid, [c.concept_id for c in found])
    return ProbeAnswerOut(
        probe_answer_id=probe_answer_id,
        probe_id=probe_id,
        answer_id=row.answer_id,
        option_label=body.option_label,
        is_correct=correct,
        correct_label=probe.correct_label,
        answered_at=at,
        gaps=[GapOut.of(g) for g in moved],
    )


@router.post("/probes/{probe_id}/answer", response_model=ProbeAnswerOut, status_code=201)
async def answer_probe(
    probe_id: int,
    body: ProbeAnswerIn,
    request: Request,
    principal: Student,
    idempotency_key: Annotated[str, Header(min_length=1, max_length=200)],
) -> ProbeAnswerOut:
    """Answer the probe on one of the student's wrong answers. Right suggests the wrong answer
    was a slip; wrong is evidence of the gap. Either way the gap profile moves, and the
    concepts it moved come back. One probe answer per answer."""
    sid = student_id(principal)

    async def run() -> dict[str, Any]:
        return (await _answer_probe(request, sid, probe_id, body)).model_dump(mode="json")

    idempotency: Idempotency = request.app.state.idempotency
    try:
        value = await idempotency.run(
            f"{principal.user_id}:POST /v1/probes/{probe_id}/answer:{idempotency_key}",
            fingerprint(body.model_dump(mode="json")),
            run,
        )
    except IdempotencyConflict as exc:
        raise ApiError(409, "idempotency_conflict", str(exc)) from exc
    return ProbeAnswerOut.model_validate(value)


@router.get("/me/gaps", response_model=GapsOut)
async def my_gaps(
    request: Request,
    principal: Student,
    concept_id: ConceptList = None,
    evidence: Annotated[int, Query(ge=0, le=50)] = 5,
) -> GapsOut:
    """The student's gap profile, most likely gap first. Each concept carries its latest
    `evidence` rows: what moved it, by how much, and when."""
    sid = student_id(principal)
    async with runtime_transaction(request.app.state.pool, sid) as conn:
        found = await gap_store.profile(conn, sid, concept_id, evidence)
    return GapsOut(gaps=[GapOut.of(g) for g in found])
