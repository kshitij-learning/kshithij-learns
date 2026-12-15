"""The layer routes (baseline §12 `layers`): generate a layer for one concept or every locked
concept under a node, and read one concept's layer: L1 (B20), L2, L3 and L4 (B21), L9 core
(B22), L5 (B23),
L6+7 and L8 (B24) and the L1 back-links `L1B` (B25); the vocabulary lock (B22); the L5
bake-off and the golden set (B23).

Ops and admin generate and propose; faculty review what is staged in the Studio (one
`layer_l<n>` item per concept, one `vocabulary` item per subject, whose approval is the lock);
faculty, ops and admin read.
"""

import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from kshitij.kernel.auth import Principal, require_roles
from kshitij.kernel.errors import ApiError
from kshitij.kernel.models import StrictModel, Usd
from kshitij.layers.bakeoff import RULE, THRESHOLD, Bakeoff, BakeoffBuilder
from kshitij.layers.builder import LayerBuilder, LayerError, LayerRun
from kshitij.layers.vocabulary import VocabularyBuilder
from kshitij.llm.api import to_api_error
from kshitij.llm.types import LlmError
from kshitij.resilience import BulkheadFull, CircuitOpen, TimedOut

router = APIRouter(prefix="/v1/layers", tags=["layers"])
vocabulary_router = APIRouter(prefix="/v1/vocabulary", tags=["layers"])
bakeoff_router = APIRouter(prefix="/v1/l5/bakeoff", tags=["layers"])
legacy_router = APIRouter(prefix="/v1/eval/legacy-bank", tags=["layers"])
Ops = Annotated[Principal, Depends(require_roles("ops", "admin"))]
Reader = Annotated[Principal, Depends(require_roles("faculty", "ops", "admin"))]
Admin = Annotated[Principal, Depends(require_roles("admin"))]
Layer = Literal["L1", "L2", "L3", "L4", "L5", "L9", "L6", "L8", "L1B"]
FAILURES = (LayerError, LlmError, CircuitOpen, BulkheadFull, TimedOut)


class LayerRunIn(StrictModel):
    scope_id: str = Field(min_length=1, max_length=120, description="a concept, or any node above")
    run_cap_usd: Decimal | None = Field(default=None, gt=0)
    regenerate: bool = Field(default=False, description="also rebuild approved concepts")
    fresh: bool = Field(
        default=False, description="call the model again instead of replaying cached answers"
    )


class LayerFlagOut(StrictModel):
    code: str
    field: str
    message: str


class LayerConceptOut(StrictModel):
    concept_id: str
    status: Literal["staged", "human", "skipped", "blocked"]
    reason: str
    item_id: UUID | None
    attempts: int
    cost_usd: Usd
    flags: list[LayerFlagOut]


class LayerRunOut(StrictModel):
    layer: str
    scope_id: str
    subject: str
    concepts: list[LayerConceptOut]
    cost_usd: Usd


class LayerReadOut(StrictModel):
    concept_id: str
    layer: str
    state: str | None
    pending_item_id: UUID | None
    record: dict[str, Any] | None = Field(description="the approved content of this layer")
    factsheet: dict[str, Any] | None = Field(description="L1 only: the same as record")
    evidence: dict[str, Any]
    evidence_at_approval: dict[str, Any] | None
    approved_by: str | None
    approved_at: datetime.datetime | None


def _builder(request: Request) -> LayerBuilder:
    return request.app.state.layers  # type: ignore[no-any-return]


def _error(exc: Exception) -> ApiError:
    if isinstance(exc, LayerError):
        return ApiError(exc.status, exc.code, str(exc))
    return to_api_error(exc)


def _run(run: LayerRun) -> LayerRunOut:
    return LayerRunOut(
        layer=run.layer,
        scope_id=run.scope_id,
        subject=run.subject,
        concepts=[
            LayerConceptOut(
                concept_id=c.concept_id,
                status=c.status,  # type: ignore[arg-type]  # ConceptRun's statuses
                reason=c.reason,
                item_id=c.item_id,
                attempts=len(c.outcome.attempts) if c.outcome else 0,
                cost_usd=c.cost_usd,
                flags=[
                    LayerFlagOut(code=f["code"], field=str(f["field"]), message=f["message"])
                    for f in c.flags
                ],
            )
            for c in run.concepts
        ],
        cost_usd=run.cost_usd,
    )


@router.post("/{layer}/generate", response_model=LayerRunOut)
async def generate(layer: Layer, body: LayerRunIn, request: Request, _: Ops) -> LayerRunOut:
    """Build the layer for the locked concepts at or under `scope_id`, one review item per
    concept. Needs the subject's manifest locked (409 `not_locked`). Concepts waiting for
    review, and approved ones unless `regenerate`, are skipped without a call; a concept
    whose previous layer is not approved is `blocked`."""
    try:
        run = await _builder(request).generate(
            layer, body.scope_id, body.run_cap_usd, body.regenerate, body.fresh
        )
    except FAILURES as exc:
        raise _error(exc) from exc
    return _run(run)


@router.post("/{layer}/{concept_id}/revise", response_model=LayerRunOut)
async def revise(layer: Layer, concept_id: str, request: Request, principal: Ops) -> LayerRunOut:
    """Stage the concept's approved record again, unchanged and without a model call, for
    faculty to correct its text in the Studio (L5 only, v0.50). Approval rewrites it and keeps
    every misconception's id. 409 `not_approved` with nothing to revise, `pending` while an
    item waits; 422 `not_revisable` for another layer."""
    try:
        return _run(await _builder(request).revise(layer, concept_id, principal.user_id))
    except FAILURES as exc:
        raise _error(exc) from exc


@router.get("/{layer}/{concept_id}", response_model=LayerReadOut)
async def read(layer: Layer, concept_id: str, request: Request, _: Reader) -> LayerReadOut:
    """One concept's layer: its state, the pending review item, the approved record, and its
    evidence counted now and at approval (SQL, S1)."""
    try:
        return LayerReadOut(**await _builder(request).read(layer, concept_id))
    except LayerError as exc:
        raise _error(exc) from exc


class VocabularyLockIn(StrictModel):
    scope_id: str = Field(min_length=1, max_length=120, description="the chapter or node whose "
                          "approved L9 templates the proposal is built from")  # fmt: skip
    run_cap_usd: Decimal | None = Field(default=None, gt=0)


class VocabularyProposalOut(StrictModel):
    subject: str
    scope_id: str
    version: int = Field(description="the version approving the proposal will lock")
    new_tokens: list[str] = Field(description="template tokens not in the lock yet")
    status: Literal["staged", "human", "skipped"]
    reason: str
    item_id: UUID | None
    attempts: int
    cost_usd: Usd


class VocabularyTokenOut(StrictModel):
    token: str
    definition: str
    added_in: int


class VocabularyVersionOut(StrictModel):
    version: int
    scope_id: str
    concepts: list[str]
    aliases: list[dict[str, str]]
    approved_by: str
    approved_at: datetime.datetime


class VocabularyOut(StrictModel):
    subject: str
    version: int = Field(description="the latest locked version; 0 when none is locked")
    tokens: list[VocabularyTokenOut]
    versions: list[VocabularyVersionOut]
    pending_item_id: UUID | None


def _vocabulary(request: Request) -> VocabularyBuilder:
    return request.app.state.vocabulary  # type: ignore[no-any-return]


@vocabulary_router.post("/lock", response_model=VocabularyProposalOut)
async def propose(body: VocabularyLockIn, request: Request, _: Ops) -> VocabularyProposalOut:
    """Propose the subject's next vocabulary version from the approved L9 templates at or
    under `scope_id`, staged as one `vocabulary` review item; faculty approving it locks the
    version. 409 `l9_not_approved` while a concept in scope has no approved templates, 409
    `nothing_new` when every template token is already locked."""
    try:
        out = await _vocabulary(request).propose(body.scope_id, body.run_cap_usd)
    except FAILURES as exc:
        raise _error(exc) from exc
    return VocabularyProposalOut(
        subject=out.subject,
        scope_id=out.scope_id,
        version=out.version,
        new_tokens=out.new_tokens,
        status=out.status,  # type: ignore[arg-type]  # the loop's statuses
        reason=out.reason,
        item_id=out.outcome.item_id if out.outcome else None,
        attempts=len(out.outcome.attempts) if out.outcome else 0,
        cost_usd=out.cost_usd,
    )


@vocabulary_router.get("/{subject}", response_model=VocabularyOut)
async def vocabulary(subject: str, request: Request, _: Reader) -> VocabularyOut:
    """The subject's latest locked vocabulary, every locked version, and a proposal waiting
    for review."""
    return VocabularyOut(**await _vocabulary(request).read(subject))


class BakeoffIn(StrictModel):
    scope_id: str = Field(min_length=1, max_length=120, description="the chapter or node to run")
    run_cap_usd: Decimal | None = Field(default=None, gt=0, description="for both arms together")


class BakeoffArmOut(StrictModel):
    concept_id: str
    label: Literal["A", "B"]
    status: Literal["staged", "human"]
    attempts: int
    item_id: UUID | None


class BakeoffOut(StrictModel):
    run_id: str
    subject: str
    scope_id: str
    rule: str = Field(description="the decision rule, fixed before the run")
    arms: list[BakeoffArmOut] = Field(description="blind: which model is behind a label is "
                                      "not shown until the bake-off is scored")  # fmt: skip
    cost_usd: Usd


class BakeoffReadOut(StrictModel):
    run_id: str
    subject: str
    scope_id: str
    rule: str
    items: list[dict[str, Any]]
    judged: int
    to_judge: int
    scored: dict[str, Any] | None
    promoted: bool
    voided: bool
    void_reason: str | None
    recall: dict[str, Any] | None


class BakeoffRunOut(StrictModel):
    run_id: str
    created_at: datetime.datetime
    scored: bool
    promoted: bool
    voided: bool
    void_reason: str | None


class BakeoffVoidIn(StrictModel):
    reason: str = Field(min_length=3, max_length=300, description="why the run is void")


class BakeoffVoidOut(StrictModel):
    run_id: str
    voided: bool
    reason: str
    withdrawn: list[UUID] = Field(description="the blind items withdrawn from the queue")


class RecallIn(StrictModel):
    threshold: float = Field(default=THRESHOLD, ge=0.5, le=0.99)


class RecallOut(StrictModel):
    run_id: str
    measured: dict[str, Any]
    item_id: UUID | None


class LegacyImportIn(StrictModel):
    uri: str = Field(min_length=1, max_length=500, description="a CSV in the papers bucket")
    subject: str = Field(min_length=1, max_length=60)
    scope_id: str = Field(min_length=1, max_length=120, description="the chapter it covers")


class LegacyImportOut(StrictModel):
    scope_id: str
    added: int
    already_loaded: int


def _bakeoff(request: Request) -> BakeoffBuilder:
    return request.app.state.bakeoff  # type: ignore[no-any-return]


def _blind(run: Bakeoff) -> BakeoffOut:
    return BakeoffOut(
        run_id=run.run_id,
        subject=run.subject,
        scope_id=run.scope_id,
        rule=RULE,
        arms=[
            BakeoffArmOut(
                concept_id=a.concept_id,
                label=a.label,  # type: ignore[arg-type]  # A or B
                status=a.status,  # type: ignore[arg-type]  # the loop's statuses
                attempts=a.attempts,
                item_id=a.item_id,
            )
            for a in sorted(run.arms, key=lambda a: (a.concept_id, a.label))
        ],
        cost_usd=run.cost_usd,
    )


@bakeoff_router.post("", response_model=BakeoffOut)
async def bakeoff(body: BakeoffIn, request: Request, principal: Ops) -> BakeoffOut:
    """Run the L5 bake-off (doc 99 §5): Gemini 3.8 Flash and Gemini 4 Argon on every locked
    concept at or under `scope_id`, each arm staged as one blind `l5_bakeoff` item labelled A
    or B. Needs approved L9 for every concept (409 `not_ready`) and the subject's locked
    vocabulary (409 `vocabulary_not_locked`)."""
    try:
        run = await _bakeoff(request).start(body.scope_id, principal.user_id, body.run_cap_usd)
    except FAILURES as exc:
        raise _error(exc) from exc
    return _blind(run)


@bakeoff_router.get("", response_model=list[BakeoffRunOut])
async def bakeoff_runs(scope_id: str, request: Request, _: Ops) -> list[BakeoffRunOut]:
    """Every bake-off over a scope, newest first (no model named)."""
    return [BakeoffRunOut(**r) for r in await _bakeoff(request).runs(scope_id)]


@bakeoff_router.post("/{run_id}/void", response_model=BakeoffVoidOut)
async def bakeoff_void(
    run_id: str, body: BakeoffVoidIn, request: Request, principal: Ops
) -> BakeoffVoidOut:
    """Void a run: its pending blind items are withdrawn (rejected, code `other`, audited)
    and it can never be scored, promoted or matched (409 `voided`). A promoted run cannot
    be voided (409 `promoted`)."""
    try:
        return BakeoffVoidOut(
            **await _bakeoff(request).void(run_id, principal.user_id, body.reason)
        )
    except LayerError as exc:
        raise _error(exc) from exc


@bakeoff_router.get("/{run_id}", response_model=BakeoffReadOut)
async def bakeoff_read(run_id: str, request: Request, _: Ops) -> BakeoffReadOut:
    """How far the blind review is; once scored, the report with the models named."""
    try:
        return BakeoffReadOut(**await _bakeoff(request).read(run_id))
    except LayerError as exc:
        raise _error(exc) from exc


@bakeoff_router.post("/{run_id}/score", response_model=dict[str, Any])
async def bakeoff_score(run_id: str, request: Request, _: Ops) -> dict[str, Any]:
    """Score every arm from the blind verdicts and choose the model by the rule fixed before
    the run. 409 `not_judged` while a blind item waits for review."""
    try:
        return await _bakeoff(request).score(run_id)
    except LayerError as exc:
        raise _error(exc) from exc


@bakeoff_router.post("/{run_id}/promote", response_model=dict[str, Any])
async def bakeoff_promote(run_id: str, request: Request, _: Ops) -> dict[str, Any]:
    """Stage the chosen arm's reviewed records as `layer_l5` items, with no model call."""
    try:
        return await _bakeoff(request).promote(run_id)
    except LayerError as exc:
        raise _error(exc) from exc


@bakeoff_router.post("/{run_id}/recall", response_model=RecallOut)
async def bakeoff_recall(run_id: str, body: RecallIn, request: Request, _: Ops) -> RecallOut:
    """Match the golden set in the run's scope to each arm by embedding, and stage the
    matches as one `l5_recall` item to confirm. 409 `no_golden_set` when none is loaded."""
    try:
        return RecallOut(**await _bakeoff(request).recall(run_id, body.threshold))
    except FAILURES as exc:
        raise _error(exc) from exc


@legacy_router.post("/import", response_model=LegacyImportOut)
async def legacy_import(
    body: LegacyImportIn, request: Request, principal: Admin
) -> LegacyImportOut:
    """Load the old bank for one chapter from a CSV in the papers bucket into the golden set
    (`eval.legacy_bank`), which no prompt reads."""
    try:
        data = await request.app.state.intake.store.get(body.uri)
    except (ValueError, FileNotFoundError) as exc:
        raise ApiError(422, "invalid_uri", str(exc)) from exc
    try:
        found = await _bakeoff(request).load_legacy(
            body.subject, body.scope_id, body.uri, data, principal.user_id
        )
    except LayerError as exc:
        raise _error(exc) from exc
    return LegacyImportOut(**found)
