"""Dedupe routes (B14). Ops and admin run and calibrate; faculty, ops and admin read pairs.

- `POST /v1/dedupe/run` `{paper_id?, threshold?}`: hash and embed approved questions, flag
  exact and near duplicates.
- `POST /v1/dedupe/calibrate` `{paper_ids}`: similarity of one question read twice against
  different questions, from the papers' transcriptions, and a suggested threshold.
- `GET /v1/dedupe/pairs?status=`: the flagged pairs, newest first.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field

from kshitij.kernel.auth import Principal, require_roles
from kshitij.kernel.errors import ApiError
from kshitij.kernel.models import StrictModel, Usd
from kshitij.llm.api import to_api_error
from kshitij.llm.types import LlmError, NotEmbedded, UnknownEntity
from kshitij.papers.dedupe import THRESHOLD, Dedupe
from kshitij.resilience import BulkheadFull, CircuitOpen, TimedOut

router = APIRouter(prefix="/v1/dedupe", tags=["papers"])
Ops = Annotated[Principal, Depends(require_roles("ops", "admin"))]
Reader = Annotated[Principal, Depends(require_roles("faculty", "ops", "admin"))]
FAILURES = (LlmError, CircuitOpen, BulkheadFull, TimedOut)


class DedupeRunIn(StrictModel):
    paper_id: str | None = Field(default=None, max_length=40)
    threshold: float = Field(default=THRESHOLD, ge=0.5, le=1.0)


class PairOut(StrictModel):
    question_id: str
    duplicate_of: str
    kind: Literal["exact", "near"]
    similarity: float


class DedupeRunOut(StrictModel):
    questions: int
    hashed: int
    embedded: int
    threshold: float
    exact: list[PairOut]
    near: list[PairOut]
    cost_usd: Usd


class CalibrateIn(StrictModel):
    paper_ids: list[str] = Field(min_length=1, max_length=20)


class CalibrationOut(StrictModel):
    same: list[float]
    different: list[float]
    suggested: float | None
    cost_usd: Usd


class FlaggedOut(StrictModel):
    question_id: str
    duplicate_of: str
    kind: Literal["exact", "near"]
    similarity: float
    threshold: float
    status: Literal["flagged", "confirmed", "dismissed"]


class FlaggedListOut(StrictModel):
    pairs: list[FlaggedOut]


def _dedupe(request: Request) -> Dedupe:
    return request.app.state.dedupe  # type: ignore[no-any-return]


def _error(exc: Exception) -> ApiError:
    if isinstance(exc, (UnknownEntity, NotEmbedded)):
        return ApiError(422, "not_embeddable", str(exc))
    return to_api_error(exc)


@router.post("/run", response_model=DedupeRunOut)
async def run(request: Request, _: Ops, body: DedupeRunIn | None = None) -> DedupeRunOut:
    body = body or DedupeRunIn()
    try:
        out = await _dedupe(request).run(body.paper_id, body.threshold)
    except (*FAILURES, UnknownEntity, NotEmbedded) as exc:
        raise _error(exc) from exc
    return DedupeRunOut(
        questions=out.questions,
        hashed=out.hashed,
        embedded=out.embedded,
        threshold=out.threshold,
        exact=[
            PairOut(question_id=a, duplicate_of=b, kind="exact", similarity=1.0)
            for a, b in out.exact
        ],
        near=[
            PairOut(question_id=a, duplicate_of=b, kind="near", similarity=s)
            for a, b, s in out.near
        ],
        cost_usd=out.cost_usd,
    )


@router.post("/calibrate", response_model=CalibrationOut)
async def calibrate(body: CalibrateIn, request: Request, _: Ops) -> CalibrationOut:
    try:
        found = await _dedupe(request).calibrate(body.paper_ids)
    except FAILURES as exc:
        raise _error(exc) from exc
    return CalibrationOut(
        same=found.same,
        different=found.different,
        suggested=found.suggested,
        cost_usd=found.cost_usd,
    )


@router.get("/pairs", response_model=FlaggedListOut)
async def pairs(
    request: Request,
    _: Reader,
    status: Annotated[Literal["flagged", "confirmed", "dismissed"] | None, Query()] = None,
) -> FlaggedListOut:
    async with _dedupe(request).pool.connection() as conn:
        rows = await (
            await conn.execute(
                "SELECT question_id, duplicate_of, kind, similarity, threshold, status "
                "FROM question_duplicates WHERE (%(s)s::text IS NULL OR status = %(s)s) "
                "ORDER BY created_at DESC, question_id LIMIT 500",
                {"s": status},
            )
        ).fetchall()
    return FlaggedListOut(
        pairs=[
            FlaggedOut(
                question_id=r[0],
                duplicate_of=r[1],
                kind=r[2],
                similarity=float(r[3]),
                threshold=float(r[4]),
                status=r[5],
            )
            for r in rows
        ]
    )
