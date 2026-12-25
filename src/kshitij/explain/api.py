"""Cost and decision APIs (baseline §9, §12; B06).

GET /v1/cost/summary, /v1/cost/by/{dimension}, /v1/cost/entity/{type}/{id},
/v1/cost/estimates: ops and admin; grouping by student is admin only.
GET /v1/decisions, /v1/decisions/explain: ops, admin and faculty (the Studio's "why").
GET /v1/ops/status (B44): this instance's breakers, today's spend, runs and review queue.
POST /v1/ops/review-digest (B51): the worker role; Cloud Scheduler calls it once a day.
Dates are UTC calendar days; the default window is the last 30 days, the longest 366.
"""

import datetime
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from kshitij.explain.costs import CallLine, Costs, Dimension, Totals
from kshitij.explain.decisions import MAX_DEPTH, DecisionRow, Decisions
from kshitij.explain.status import Status, read_status
from kshitij.explain.window import BadQuery, Window, entity_ref
from kshitij.kernel.auth import Principal, require_roles
from kshitij.kernel.errors import ApiError
from kshitij.kernel.events import emit
from kshitij.kernel.models import StrictModel, Usd

router = APIRouter(prefix="/v1", tags=["explain"])
Ops = Annotated[Principal, Depends(require_roles("ops", "admin"))]
Worker = Annotated[Principal, Depends(require_roles("worker"))]
Readers = Annotated[Principal, Depends(require_roles("ops", "admin", "faculty"))]
Since = Annotated[datetime.date | None, Query(alias="from")]
Until = Annotated[datetime.date | None, Query(alias="to")]


def _window(since: datetime.date | None, until: datetime.date | None) -> Window:
    try:
        return Window.of(since, until)
    except BadQuery as exc:
        raise ApiError(422, "invalid_query", str(exc)) from exc


def _bad(exc: BadQuery) -> ApiError:
    return ApiError(422, "invalid_query", str(exc))


class TotalsOut(StrictModel):
    calls: int
    cost_usd: Usd
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    thinking_tokens: int
    thinking_usd: Usd
    failed_usd: Usd
    retry_usd: Usd
    cache_hits: int
    saved_usd: Usd


def _totals(totals: Totals) -> TotalsOut:
    return TotalsOut(**totals.__dict__)


class SummaryOut(StrictModel):
    start: datetime.datetime
    end: datetime.datetime
    service: str | None
    totals: TotalsOut


@router.get("/cost/summary", response_model=SummaryOut)
async def cost_summary(
    request: Request, _: Ops, since: Since = None, until: Until = None, service: str | None = None
) -> SummaryOut:
    """Totals for a window: spend, tokens by type, and the shares on thinking, failures,
    retries and what the result cache saved."""
    window = _window(since, until)
    totals = await Costs(request.app.state.pool).summary(window, service)
    return SummaryOut(start=window.start, end=window.end, service=service, totals=_totals(totals))


class GroupOut(StrictModel):
    key: str | None
    totals: TotalsOut


class GroupsOut(StrictModel):
    dimension: str
    start: datetime.datetime
    end: datetime.datetime
    groups: list[GroupOut]
    next_cursor: str | None


@router.get("/cost/by/{dimension}", response_model=GroupsOut)
async def cost_by(
    dimension: Dimension,
    request: Request,
    principal: Ops,
    since: Since = None,
    until: Until = None,
    service: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    cursor: str | None = None,
) -> GroupsOut:
    """The same totals per group, largest spend first."""
    if dimension == "student" and "admin" not in principal.roles:
        raise ApiError(403, "forbidden", "Cost per student requires: admin.")
    window = _window(since, until)
    try:
        groups, next_cursor = await Costs(request.app.state.pool).by(
            dimension, window, service, limit, cursor
        )
    except BadQuery as exc:
        raise _bad(exc) from exc
    return GroupsOut(
        dimension=dimension,
        start=window.start,
        end=window.end,
        groups=[GroupOut(key=g.key, totals=_totals(g.totals)) for g in groups],
        next_cursor=next_cursor,
    )


class CallOut(StrictModel):
    call_id: UUID
    created_at: datetime.datetime
    service: str
    task: str
    model: str
    status: str
    attempt: int
    input_tokens: int
    output_tokens: int
    thinking_tokens: int
    cost_usd: Usd


class EntityCostOut(StrictModel):
    entity_type: str
    entity_id: str
    totals: TotalsOut
    calls: list[CallOut]
    next_cursor: str | None


def _call(line: CallLine) -> CallOut:
    return CallOut(**line.__dict__)


@router.get("/cost/entity/{entity_type}/{entity_id}", response_model=EntityCostOut)
async def cost_entity(
    entity_type: str,
    entity_id: str,
    request: Request,
    _: Ops,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    cursor: str | None = None,
) -> EntityCostOut:
    """Which calls produced a record, and what they cost (all time)."""
    try:
        lines, totals, next_cursor = await Costs(request.app.state.pool).entity(
            entity_type, entity_id, limit, cursor
        )
    except BadQuery as exc:
        raise _bad(exc) from exc
    return EntityCostOut(
        entity_type=entity_type,
        entity_id=entity_id,
        totals=_totals(totals),
        calls=[_call(line) for line in lines],
        next_cursor=next_cursor,
    )


class EstimateOut(StrictModel):
    estimate_id: str
    description: str
    unit: str
    estimate_usd: Usd
    source: str
    brick: str
    units_seen: int
    actual_usd: Usd | None
    ratio: Decimal | None
    status: str


class EstimatesOut(StrictModel):
    estimates: list[EstimateOut]


@router.get("/cost/estimates", response_model=EstimatesOut)
async def cost_estimates(request: Request, _: Ops) -> EstimatesOut:
    """Each planning estimate (doc 17) next to the measured cost per unit."""
    lines = await Costs(request.app.state.pool).estimates()
    return EstimatesOut(
        estimates=[
            EstimateOut(
                **line.__dict__,
                status="measured" if line.units_seen else "no data yet",
            )
            for line in lines
        ]
    )


class DecisionOut(StrictModel):
    decision_id: UUID
    trace_id: str | None
    kind: str
    entity_type: str
    entity_id: str
    inputs_ref: list[str]
    outcome: str
    confidence: Decimal | None
    reason: str | None
    alternatives: Any
    actor: str
    prompt_version: str | None
    call_id: UUID | None
    created_at: datetime.datetime


def _decision(row: DecisionRow) -> DecisionOut:
    return DecisionOut(**row.__dict__)


class DecisionsOut(StrictModel):
    decisions: list[DecisionOut]
    next_cursor: str | None


@router.get("/decisions", response_model=DecisionsOut)
async def list_decisions(
    request: Request,
    _: Readers,
    since: Since = None,
    until: Until = None,
    kind: str | None = None,
    entity: Annotated[str | None, Query(description="'<entity_type>:<entity_id>'")] = None,
    trace_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
) -> DecisionsOut:
    """Decisions, newest first."""
    window = _window(since, until)
    try:
        rows, next_cursor = await Decisions(request.app.state.pool).list(
            window, kind, entity, trace_id, limit, cursor
        )
    except BadQuery as exc:
        raise _bad(exc) from exc
    return DecisionsOut(decisions=[_decision(r) for r in rows], next_cursor=next_cursor)


class ChainDecisionOut(StrictModel):
    depth: int
    decision: DecisionOut


class ChainEntityOut(StrictModel):
    entity_type: str
    entity_id: str
    depth: int
    calls: int
    cost_usd: Usd


class ExplanationOut(StrictModel):
    entity_type: str
    entity_id: str
    max_depth: int
    truncated: bool
    cost_usd: Usd
    decisions: list[ChainDecisionOut]
    entities: list[ChainEntityOut]
    unreadable_refs: list[str]


@router.get("/decisions/explain", response_model=ExplanationOut)
async def explain(
    request: Request,
    _: Readers,
    entity: Annotated[str, Query(description="'<entity_type>:<entity_id>'")],
) -> ExplanationOut:
    """The decisions behind a record, the decisions those rest on, and every call's cost."""
    try:
        entity_ref(entity)
        found = await Decisions(request.app.state.pool).explain(entity)
    except BadQuery as exc:
        raise _bad(exc) from exc
    return ExplanationOut(
        entity_type=found.entity_type,
        entity_id=found.entity_id,
        max_depth=MAX_DEPTH,
        truncated=found.truncated,
        cost_usd=found.cost_usd,
        decisions=[ChainDecisionOut(depth=d, decision=_decision(r)) for d, r in found.decisions],
        entities=[ChainEntityOut(**e.__dict__) for e in found.entities],
        unreadable_refs=found.unreadable_refs,
    )


class BreakerOut(StrictModel):
    name: str
    state: str


class ServiceSpendOut(StrictModel):
    service: str
    spent_usd: Usd


class StatusOut(StrictModel):
    environment: str
    service: str
    schema_version: str
    content_versions: list[str]
    breakers: list[BreakerOut]
    daily_cap_usd: Usd
    spent_today_usd: Usd
    today_by_service: list[ServiceSpendOut]
    runs: dict[str, int]
    review_pending: int
    review_oldest_seconds: int | None
    dashboards_url: str


@router.get("/ops/status", response_model=StatusOut)
async def ops_status(request: Request, _: Ops) -> StatusOut:
    """Breakers, budget, runs and review queue at a glance. Breakers live in memory, so they
    are those of the instance that answers; the chat service keeps its own. The cap is this
    service's; spend counts what open batches hold in reserve, as the budget guard does."""
    state = request.app.state
    found: Status = await read_status(state.pool, state.gateway)
    return StatusOut(
        environment=state.settings.environment,
        service=state.gateway.service,
        schema_version=state.schema_head,
        content_versions=list((await state.live.current()).versions),
        breakers=[BreakerOut(name=n, state=s) for n, s in found.breakers],
        daily_cap_usd=state.gateway.daily_cap_usd,
        spent_today_usd=found.spent_today,
        today_by_service=[ServiceSpendOut(service=s, spent_usd=v) for s, v in found.by_service],
        runs=found.runs,
        review_pending=found.review_pending,
        review_oldest_seconds=found.review_oldest_seconds,
        dashboards_url="https://console.cloud.google.com/monitoring/dashboards?project="
        + state.settings.gcp_project,
    )


class DigestOut(StrictModel):
    pending: int
    oldest_days: float


@router.post("/ops/review-digest", response_model=DigestOut)
async def review_digest(request: Request, _: Worker) -> DigestOut:
    """What waits for faculty, once a day (§10). It only logs the numbers: an alert policy
    decides whether the oldest item has waited too long, and emails."""
    found = await read_status(request.app.state.pool, request.app.state.gateway)
    days = round((found.review_oldest_seconds or 0) / 86400, 1)
    emit("review_digest", pending=found.review_pending, oldest_days=days)
    return DigestOut(pending=found.review_pending, oldest_days=days)
