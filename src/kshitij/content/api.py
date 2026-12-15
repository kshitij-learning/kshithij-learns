"""The card-building routes (baseline §12 `content`; B24, B25): how well the L8 keys checked
out, matching past-paper options to misconceptions, and compiling a release of cards.

Ops and admin run them; faculty review what is staged in the Studio (one `option_match` item
per question, one `content_release` item per compile, whose approval publishes the version).
"""

from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from kshitij.content.matching import Matcher
from kshitij.content.release import Releases
from kshitij.kernel.auth import Principal, require_roles
from kshitij.kernel.errors import ApiError
from kshitij.kernel.models import StrictModel, Usd
from kshitij.layers.base import LayerError
from kshitij.layers.verify import report
from kshitij.llm.api import to_api_error
from kshitij.llm.types import LlmError
from kshitij.resilience import BulkheadFull, CircuitOpen, TimedOut

router = APIRouter(prefix="/v1/content", tags=["content"])
Ops = Annotated[Principal, Depends(require_roles("ops", "admin"))]
Reader = Annotated[Principal, Depends(require_roles("faculty", "ops", "admin"))]
FAILURES = (LayerError, LlmError, CircuitOpen, BulkheadFull, TimedOut)


def _error(exc: Exception) -> ApiError:
    if isinstance(exc, LayerError):
        return ApiError(exc.status, exc.code, str(exc))
    return to_api_error(exc)


class MatchIn(StrictModel):
    scope_id: str = Field(min_length=1, max_length=120, description="a concept, or any node above")
    run_cap_usd: Decimal | None = Field(default=None, gt=0)
    regenerate: bool = Field(default=False, description="also re-match approved questions")
    fresh: bool = Field(
        default=False, description="call the model again instead of replaying cached answers"
    )


class MatchQuestionOut(StrictModel):
    question_id: str
    concept_id: str
    status: Literal["staged", "human", "skipped", "blocked"]
    reason: str
    item_id: UUID | None
    cost_usd: Usd


class MatchOut(StrictModel):
    run_id: str
    scope_id: str
    questions: list[MatchQuestionOut]
    cost_usd: Usd


class CompileIn(StrictModel):
    scope_id: str = Field(min_length=1, max_length=120)
    version_id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{2,80}$")


@router.post("/match", response_model=MatchOut)
async def match(body: MatchIn, request: Request, _: Ops) -> MatchOut:
    """Match every keyed past-paper MCQ under `scope_id` whose concept has approved L6+7:
    one reason-tier call per question, one `option_match` review item per question.
    Questions with approved matches are skipped unless `regenerate`; `fresh` skips the result
    cache (a re-match after a rejection). A budget stop or an outage fails the run with its
    own error."""
    matcher: Matcher = request.app.state.matcher
    try:
        run_id, runs = await matcher.run(
            body.scope_id, body.run_cap_usd, body.regenerate, body.fresh
        )
    except FAILURES as exc:
        raise _error(exc) from exc
    questions = [MatchQuestionOut(**r.__dict__) for r in runs]
    total = sum((q.cost_usd for q in questions), Decimal(0))
    return MatchOut(run_id=run_id, scope_id=body.scope_id, questions=questions, cost_usd=total)


@router.post("/compile", response_model=dict[str, Any])
async def compile_cards(body: CompileIn, request: Request, principal: Ops) -> dict[str, Any]:
    """Rebuild the draft version's cards from approved records (no model call), check each
    against the card contract, and stage one `content_release` item. 409 `version_frozen`
    once the version is published; 422 `cards_invalid` lists what failed."""
    releases: Releases = request.app.state.releases
    try:
        return await releases.compile(body.scope_id, body.version_id, principal.user_id)
    except LayerError as exc:
        raise _error(exc) from exc


@router.get("/key-checks", response_model=dict[str, Any])
async def key_checks(scope_id: str, request: Request, _: Reader) -> dict[str, Any]:
    """How the independent solver (§6.4) did on the L8 keys under `scope_id`: checked,
    agreed, disagreed, unverified, and what faculty did with the disagreements."""
    try:
        _, concepts = await request.app.state.layers.scope(scope_id)
    except LayerError as exc:
        raise _error(exc) from exc
    async with request.app.state.pool.connection() as conn:
        return {"scope_id": scope_id, **await report(conn, concepts)}
