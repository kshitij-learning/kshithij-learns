"""The card-building routes (baseline §12 `content`; B24, B25): how well the L8 keys checked
out, matching past-paper options to misconceptions, compiling a release of cards, and how far
each chapter's build has got (B47), and which release of it is live (B48).

Ops and admin run them; faculty review what is staged in the Studio (one `option_match` item
per question, one `content_release` item per compile, whose approval publishes the version).
Only an admin puts a published version live.
"""

import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from kshitij.content.chapters import Chapters
from kshitij.content.live import LiveVersions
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
Admin = Annotated[Principal, Depends(require_roles("admin"))]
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


@router.post("/match/{question_id}/revise", response_model=MatchQuestionOut)
async def revise_match(question_id: str, request: Request, principal: Ops) -> MatchQuestionOut:
    """Stage a question's approved match again, unchanged and with no model call, for faculty
    to correct. 409 `not_approved` with nothing to revise, `pending` while an item waits."""
    matcher: Matcher = request.app.state.matcher
    try:
        return MatchQuestionOut(**(await matcher.revise(question_id, principal.user_id)).__dict__)
    except LayerError as exc:
        raise _error(exc) from exc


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


class CellOut(StrictModel):
    state: Literal["blocked", "ready", "pending", "approved"]
    item_id: UUID | None = Field(description="the review item, while it waits for faculty")
    rejected: bool = Field(description="ready, and the last draft was rejected: run it `fresh`")


class ReleaseOut(StrictModel):
    version_id: str
    state: str
    questions: int
    cards: int
    left_out: list[str] = Field(description="questions whose options were not matched")
    item_id: UUID | None = Field(description="the release item, while it waits for faculty")
    published_by: str | None
    published_at: datetime.datetime | None
    served: bool = Field(description="the version students are served now")


class ChapterOut(StrictModel):
    chapter_id: str
    name: str
    subject: str
    concepts: int
    questions: int = Field(description="past questions with an answer, mapped to its concepts")
    awaiting_key: int
    layers_approved: int
    layers_total: int
    release: ReleaseOut | None = Field(description="the newest")
    live_version: str | None = Field(description="the release students are served now")


class ChaptersOut(StrictModel):
    chapters: list[ChapterOut]


class ConceptBuildOut(StrictModel):
    concept_id: str
    name: str
    mcq: int
    numeric: int
    awaiting_key: int
    layers: dict[str, CellOut]


class LiveChangeOut(StrictModel):
    version_id: str | None = Field(description="null: taken offline")
    previous_id: str | None = Field(description="null: nothing was live")
    changed_by: str
    changed_at: datetime.datetime


class LiveIn(StrictModel):
    version_id: str | None = Field(
        pattern=r"^[a-z0-9][a-z0-9._-]{2,80}$",
        description="a published release of this chapter; null takes the chapter offline",
    )


class LiveOut(StrictModel):
    chapter_id: str
    version_id: str | None
    previous_id: str | None
    changed: bool = Field(description="false when it was already so; nothing is logged then")


class MergedTokenOut(StrictModel):
    token: str
    use: str


class ChapterVocabularyOut(StrictModel):
    state: Literal["blocked", "ready", "pending", "approved"]
    item_id: UUID | None
    new_tokens: list[str] = Field(description="template tokens outside the subject's lock")
    merged: list[MergedTokenOut] = Field(description="tokens a lock merged into another: the "
                                         "drafts still using one need an edit")  # fmt: skip


class MatchStateOut(CellOut):
    question_id: str
    concept_id: str


class ChapterBuildOut(StrictModel):
    chapter_id: str
    name: str
    subject: str
    concepts: list[ConceptBuildOut]
    vocabulary: ChapterVocabularyOut
    questions: list[MatchStateOut] = Field(description="the keyed MCQs, whose options are matched")
    releases: list[ReleaseOut] = Field(description="newest first")
    live_version: str | None = Field(description="the release students are served now")
    live_history: list[LiveChangeOut] = Field(description="the latest changes, newest first")
    next_version: str = Field(description="the open draft, else the next number")
    spent: dict[str, Usd] = Field(description="model cost per step: a layer, vocabulary, match")


@router.get("/chapters", response_model=ChaptersOut)
async def chapters(request: Request, _: Reader) -> dict[str, Any]:
    """Every chapter of a locked subject, the most past questions first."""
    found: Chapters = request.app.state.chapters
    return {"chapters": await found.listing()}


@router.get("/chapters/{chapter_id}", response_model=ChapterBuildOut)
async def chapter(chapter_id: str, request: Request, _: Reader) -> dict[str, Any]:
    """One chapter's build: each concept's layers, the vocabulary, the option matches, the
    releases and the cost of each step. A `ready` step is one its own route accepts."""
    found: Chapters = request.app.state.chapters
    try:
        return await found.read(chapter_id)
    except LayerError as exc:
        raise _error(exc) from exc


@router.put("/chapters/{chapter_id}/live", response_model=LiveOut)
async def go_live(
    chapter_id: str, body: LiveIn, request: Request, principal: Admin
) -> dict[str, Any]:
    """Serve one of the chapter's published releases to students, go back to an earlier one, or
    take the chapter offline. Other chapters are untouched; answers already given and tests
    already started keep their version. Every instance serves the change within seconds."""
    live: LiveVersions = request.app.state.live
    try:
        return await live.change(chapter_id, body.version_id, principal.user_id)
    except LayerError as exc:
        raise _error(exc) from exc
