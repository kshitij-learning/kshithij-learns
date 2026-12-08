"""The layer routes (baseline §12 `layers`): generate a layer for one concept or every locked
concept under a node, and read one concept's layer: L1 (B20), L2, L3 and L4 (B21).

Ops and admin generate; faculty review what is staged in the Studio (one `layer_l<n>` item
per concept); faculty, ops and admin read.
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
from kshitij.layers.builder import LayerBuilder, LayerError, LayerRun
from kshitij.llm.api import to_api_error
from kshitij.llm.types import LlmError
from kshitij.resilience import BulkheadFull, CircuitOpen, TimedOut

router = APIRouter(prefix="/v1/layers", tags=["layers"])
Ops = Annotated[Principal, Depends(require_roles("ops", "admin"))]
Reader = Annotated[Principal, Depends(require_roles("faculty", "ops", "admin"))]
Layer = Literal["L1", "L2", "L3", "L4"]
FAILURES = (LayerError, LlmError, CircuitOpen, BulkheadFull, TimedOut)


class LayerRunIn(StrictModel):
    scope_id: str = Field(min_length=1, max_length=120, description="a concept, or any node above")
    run_cap_usd: Decimal | None = Field(default=None, gt=0)
    regenerate: bool = Field(default=False, description="also rebuild approved concepts")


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
            layer, body.scope_id, body.run_cap_usd, body.regenerate
        )
    except FAILURES as exc:
        raise _error(exc) from exc
    return _run(run)


@router.get("/{layer}/{concept_id}", response_model=LayerReadOut)
async def read(layer: Layer, concept_id: str, request: Request, _: Reader) -> LayerReadOut:
    """One concept's layer: its state, the pending review item, the approved record, and its
    evidence counted now and at approval (SQL, S1)."""
    try:
        return LayerReadOut(**await _builder(request).read(layer, concept_id))
    except LayerError as exc:
        raise _error(exc) from exc
