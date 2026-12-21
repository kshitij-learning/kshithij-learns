"""Concept-mapping routes (B15).

- `POST /v1/mapping/run` (ops, admin) `{subject, paper_id?, run_cap_usd?, remap?}`: map the
  subject's approved questions onto its locked graph (409 `not_locked` before the lock, 422
  `bad_patterns` if a lexical pattern names an unlocked concept).
- `GET /v1/mapping/questions/{id}` (faculty, ops, admin): every mapping of one question,
  newest first: which signal decided, its candidates and why.
- `POST /v1/mapping/agreement` (faculty, ops, admin) `{tags: [{question_id, concept_id}]}`:
  how often the applied mapping agrees with a faculty-tagged sample (the B15 exit).
"""

from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from kshitij.kernel.auth import Principal, require_roles
from kshitij.kernel.errors import ApiError
from kshitij.kernel.models import StrictModel, Usd
from kshitij.llm.api import to_api_error
from kshitij.llm.types import LlmError
from kshitij.mapping.mapper import MapError, Mapper
from kshitij.resilience import BulkheadFull, CircuitOpen, TimedOut

router = APIRouter(prefix="/v1/mapping", tags=["mapping"])
Ops = Annotated[Principal, Depends(require_roles("ops", "admin"))]
Reader = Annotated[Principal, Depends(require_roles("faculty", "ops", "admin"))]
Subject = Literal["Mathematics", "Physics", "Chemistry"]
FAILURES = (MapError, LlmError, CircuitOpen, BulkheadFull, TimedOut)


class MapIn(StrictModel):
    subject: Subject
    paper_id: str | None = Field(default=None, max_length=40)
    run_cap_usd: Decimal | None = Field(default=None, gt=0, le=10)
    remap: bool = False


class MappedOut(StrictModel):
    question_id: str
    signal: Literal["lexical", "lexical+semantic", "llm"]
    concept_id: str | None
    confidence: float
    status: Literal["applied", "review"]
    candidates: list[str]
    supporting: list[str]
    reason: str
    cost_usd: Usd


class MapRunOut(StrictModel):
    subject: str
    run_id: str
    mapped: list[MappedOut]
    skipped: int
    review_item_ids: list[str]
    frequency_rows: int
    co_tested_edges: int
    cost_usd: Usd


class MappingRowOut(StrictModel):
    run_id: str
    signal: str
    concept_id: str | None
    confidence: float | None
    status: str
    candidates: list[str]
    supporting: list[str]
    reason: str


class QuestionMappingsOut(StrictModel):
    question_id: str
    mappings: list[MappingRowOut]


class TagIn(StrictModel):
    question_id: str = Field(max_length=60)
    concept_id: str = Field(max_length=100)


class AgreementIn(StrictModel):
    tags: list[TagIn] = Field(min_length=1, max_length=500)


class DisagreementOut(StrictModel):
    question_id: str
    tagged: str
    mapped: str | None
    signal: str | None


class AgreementOut(StrictModel):
    tagged: int
    agreed: int
    unmapped: int
    agreement: float
    by_signal: dict[str, list[int]]  # signal -> [agreed, tagged]
    disagreements: list[DisagreementOut]


def _mapper(request: Request) -> Mapper:
    return request.app.state.mapper  # type: ignore[no-any-return]


def _error(exc: Exception) -> ApiError:
    if isinstance(exc, MapError):
        return ApiError(exc.status, exc.code, str(exc))
    return to_api_error(exc)


@router.post("/run", response_model=MapRunOut)
async def run(body: MapIn, request: Request, _: Ops) -> MapRunOut:
    try:
        out = await _mapper(request).run(body.subject, body.paper_id, body.run_cap_usd, body.remap)
    except FAILURES as exc:
        raise _error(exc) from exc
    return MapRunOut(
        subject=out.subject,
        run_id=out.run_id,
        mapped=[
            MappedOut(
                question_id=m.question_id,
                signal=m.signal,  # type: ignore[arg-type]
                concept_id=m.concept_id,
                confidence=m.confidence,
                status=m.status,  # type: ignore[arg-type]
                candidates=[c.concept_id for c in m.candidates],
                supporting=[s["concept_id"] for s in m.supporting],
                reason=m.reason,
                cost_usd=m.cost_usd,
            )
            for m in out.mapped
        ],
        skipped=out.skipped,
        review_item_ids=out.review_item_ids,
        frequency_rows=out.frequency_rows,
        co_tested_edges=out.co_tested_edges,
        cost_usd=out.cost_usd,
    )


@router.get("/questions/{question_id}", response_model=QuestionMappingsOut)
async def question_mappings(question_id: str, request: Request, _: Reader) -> QuestionMappingsOut:
    async with _mapper(request).pool.connection() as conn:
        rows = await (
            await conn.execute(
                "SELECT run_id, signal, concept_id, confidence, status, candidates, supporting, "
                "reason FROM concept_mappings WHERE question_id = %s ORDER BY mapping_id DESC",
                (question_id,),
            )
        ).fetchall()
    if not rows:
        raise ApiError(404, "not_found", f"question {question_id} has no mapping")
    return QuestionMappingsOut(
        question_id=question_id,
        mappings=[
            MappingRowOut(
                run_id=r[0],
                signal=r[1],
                concept_id=r[2],
                confidence=r[3],
                status=r[4],
                candidates=[c["concept_id"] for c in r[5]],
                supporting=[s["concept_id"] for s in r[6]],
                reason=r[7],
            )
            for r in rows
        ],
    )


class PaperMappingOut(StrictModel):
    question_id: str
    subject: str
    signal: str
    concept_id: str | None
    confidence: float | None
    status: str


class PaperMappingsOut(StrictModel):
    paper_id: str
    questions: list[PaperMappingOut]


@router.get("/papers/{paper_id}", response_model=PaperMappingsOut)
async def paper_mappings(paper_id: str, request: Request, _: Reader) -> PaperMappingsOut:
    """The latest mapping of each of the paper's mapped questions (B46, the Studio's paper
    page), in paper order. Questions never mapped are left out."""
    async with _mapper(request).pool.connection() as conn:
        rows = await (
            await conn.execute(
                "SELECT question_id, subject, signal, concept_id, confidence, status FROM ("
                "SELECT DISTINCT ON (m.question_id) m.question_id, q.subject, m.signal, "
                "m.concept_id, m.confidence, m.status, q.order_in_paper "
                "FROM concept_mappings m JOIN questions q USING (question_id) "
                "WHERE q.paper_id = %s ORDER BY m.question_id, m.mapping_id DESC"
                ") latest ORDER BY order_in_paper",
                (paper_id,),
            )
        ).fetchall()
    return PaperMappingsOut(
        paper_id=paper_id,
        questions=[
            PaperMappingOut(
                question_id=r[0],
                subject=r[1],
                signal=r[2],
                concept_id=r[3],
                confidence=r[4],
                status=r[5],
            )
            for r in rows
        ],
    )


@router.post("/agreement", response_model=AgreementOut)
async def agreement(body: AgreementIn, request: Request, _: Reader) -> AgreementOut:
    tags = {t.question_id: t.concept_id for t in body.tags}
    async with _mapper(request).pool.connection() as conn:
        rows = await (
            await conn.execute(
                "SELECT question_id, primary_concept_id, concept_signal FROM questions "
                "WHERE question_id = ANY(%s)",
                (list(tags),),
            )
        ).fetchall()
    found = {str(r[0]): (r[1], r[2]) for r in rows}
    unknown = sorted(set(tags) - set(found))
    if unknown:
        raise ApiError(422, "unknown_questions", f"no such questions: {', '.join(unknown[:10])}")
    by_signal: dict[str, list[int]] = {}
    disagreements, agreed, unmapped = [], 0, 0
    for qid, tagged in sorted(tags.items()):
        mapped, signal = found[qid]
        if mapped is None:
            unmapped += 1
        counts = by_signal.setdefault(signal or "unmapped", [0, 0])
        counts[1] += 1
        if mapped == tagged:
            agreed += 1
            counts[0] += 1
        else:
            disagreements.append(
                DisagreementOut(question_id=qid, tagged=tagged, mapped=mapped, signal=signal)
            )
    return AgreementOut(
        tagged=len(tags),
        agreed=agreed,
        unmapped=unmapped,
        agreement=round(agreed / len(tags), 4),
        by_signal=by_signal,
        disagreements=disagreements,
    )
