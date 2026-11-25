"""The review queue over HTTP (baseline §12; B08).

GET /v1/review/items, GET /v1/review/items/{id} and GET /v1/review/stats: faculty, ops and
admin. POST /v1/review/items/{id}/approve|edit|reject: faculty only (admin is not a
superuser). Every action names the item `version` it was taken on and honours
Idempotency-Key. Drafts enter the queue from producers in code (`ReviewQueue.submit`), not
over HTTP.
"""

import datetime
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import Field

from kshitij.explain.window import BadQuery, Window
from kshitij.kernel.auth import Principal, require_roles
from kshitij.kernel.errors import ApiError
from kshitij.kernel.models import StrictModel
from kshitij.resilience import IdempotencyConflict
from kshitij.resilience.idempotency import Idempotency, fingerprint
from kshitij.review.model import (
    Action,
    ActionName,
    Item,
    ReviewConflict,
    ReviewError,
    UnknownItem,
)
from kshitij.review.queue import ReviewQueue
from kshitij.review.stats import review_stats

router = APIRouter(prefix="/v1/review", tags=["review"])
Readers = Annotated[Principal, Depends(require_roles("faculty", "ops", "admin"))]
Faculty = Annotated[Principal, Depends(require_roles("faculty"))]
StateFilter = Annotated[str, Query(pattern="^(pending|approved|edited|rejected|all)$")]


def _error(exc: Exception) -> ApiError:
    if isinstance(exc, ReviewError):
        return ApiError(422, "invalid_review", str(exc))
    if isinstance(exc, ReviewConflict):
        return ApiError(409, "review_conflict", str(exc))
    if isinstance(exc, UnknownItem):
        return ApiError(404, "not_found", str(exc))
    if isinstance(exc, IdempotencyConflict):
        return ApiError(409, "idempotency_conflict", str(exc))
    if isinstance(exc, BadQuery):
        return ApiError(422, "invalid_query", str(exc))
    raise exc


class ItemOut(StrictModel):
    item_id: UUID
    kind: str
    subject: str
    layer: str | None
    scope_type: str | None
    scope_id: str | None
    concept_id: str | None
    entity_type: str
    entity_id: str
    draft: dict[str, Any]
    source_ref: dict[str, Any] | None
    flags: list[Any]
    final: dict[str, Any] | None
    state: str
    version: int
    submitted_by: str
    created_at: datetime.datetime
    decided_by: str | None
    decided_at: datetime.datetime | None

    @classmethod
    def of(cls, item: Item) -> "ItemOut":
        return cls(**item.__dict__)


class ActionOut(StrictModel):
    action_id: UUID
    action: str
    version: int
    actor: str
    diff: list[dict[str, Any]] | None
    reason: str | None
    reason_code: str | None
    created_at: datetime.datetime

    @classmethod
    def of(cls, action: Action) -> "ActionOut":
        return cls(**action.__dict__)


class ItemDetailOut(ItemOut):
    actions: list[ActionOut]


class ItemsOut(StrictModel):
    items: list[ItemOut]
    next_cursor: str | None


def _queue(request: Request) -> ReviewQueue:
    return request.app.state.review  # type: ignore[no-any-return]


@router.get("/items", response_model=ItemsOut)
async def list_items(
    request: Request,
    _: Readers,
    state: StateFilter = "pending",
    kind: str | None = None,
    subject: str | None = None,
    layer: str | None = None,
    concept_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
) -> ItemsOut:
    """The queue, oldest first. `state=all` lists decided items too."""
    try:
        items, next_cursor = await _queue(request).items(
            state=None if state == "all" else state,
            kind=kind,
            subject=subject,
            layer=layer,
            concept_id=concept_id,
            limit=limit,
            cursor=cursor,
        )
    except BadQuery as exc:
        raise _error(exc) from exc
    return ItemsOut(items=[ItemOut.of(i) for i in items], next_cursor=next_cursor)


@router.get("/items/{item_id}", response_model=ItemDetailOut)
async def get_item(item_id: UUID, request: Request, _: Readers) -> ItemDetailOut:
    try:
        item, actions = await _queue(request).get(item_id)
    except UnknownItem as exc:
        raise _error(exc) from exc
    return ItemDetailOut(**item.__dict__, actions=[ActionOut.of(a) for a in actions])


class ApproveIn(StrictModel):
    version: int = Field(ge=1)


class EditIn(StrictModel):
    version: int = Field(ge=1)
    payload: dict[str, Any]


class RejectIn(StrictModel):
    version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=2000)
    reason_code: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]*$", max_length=60)


async def _act(
    request: Request,
    principal: Principal,
    item_id: UUID,
    action: ActionName,
    body: ApproveIn | EditIn | RejectIn,
    idempotency_key: str | None,
) -> ItemOut:
    queue = _queue(request)

    async def run() -> str:
        await queue.act(
            item_id,
            action,
            principal.user_id,
            body.version,
            payload=body.payload if isinstance(body, EditIn) else None,
            reason=body.reason if isinstance(body, RejectIn) else None,
            reason_code=body.reason_code if isinstance(body, RejectIn) else None,
        )
        return str(item_id)

    try:
        if idempotency_key is None:
            await run()
        else:
            idempotency: Idempotency = request.app.state.idempotency
            await idempotency.run(
                f"{principal.user_id}:POST /v1/review/items/{item_id}/{action}:{idempotency_key}",
                fingerprint(body.model_dump(mode="json")),
                run,
            )
        item, _ = await queue.get(item_id)
    except (ReviewError, ReviewConflict, UnknownItem, IdempotencyConflict) as exc:
        raise _error(exc) from exc
    return ItemOut.of(item)


IdempotencyKey = Annotated[str | None, Header(max_length=200)]


@router.post("/items/{item_id}/approve", response_model=ItemOut)
async def approve(
    item_id: UUID,
    body: ApproveIn,
    request: Request,
    principal: Faculty,
    idempotency_key: IdempotencyKey = None,
) -> ItemOut:
    """Approve the draft as it stands. A draft that fails its kind's validator cannot be
    approved: edit it or reject it."""
    return await _act(request, principal, item_id, "approve", body, idempotency_key)


@router.post("/items/{item_id}/edit", response_model=ItemOut)
async def edit(
    item_id: UUID,
    body: EditIn,
    request: Request,
    principal: Faculty,
    idempotency_key: IdempotencyKey = None,
) -> ItemOut:
    """Approve with changes. The audit row keeps the JSON Patch from the draft to the edit."""
    return await _act(request, principal, item_id, "edit", body, idempotency_key)


@router.post("/items/{item_id}/reject", response_model=ItemOut)
async def reject(
    item_id: UUID,
    body: RejectIn,
    request: Request,
    principal: Faculty,
    idempotency_key: IdempotencyKey = None,
) -> ItemOut:
    return await _act(request, principal, item_id, "reject", body, idempotency_key)


class GroupOut(StrictModel):
    kind: str
    subject: str
    layer: str | None
    pending: int
    approved: int
    edited: int
    rejected: int
    oldest_pending_seconds: int | None
    median_pending_seconds: int | None
    approve_rate: Decimal | None
    edit_rate: Decimal | None
    reject_rate: Decimal | None


class ReviewerOut(StrictModel):
    actor: str
    actions: int
    approved: int
    edited: int
    rejected: int
    active_hours: int
    actions_per_active_hour: Decimal


class StatsOut(StrictModel):
    window_from: datetime.date
    window_to: datetime.date
    queue: list[GroupOut]
    reviewers: list[ReviewerOut]


@router.get("/stats", response_model=StatsOut)
async def stats(
    request: Request,
    _: Readers,
    subject: str | None = None,
    since: Annotated[datetime.date | None, Query(alias="from")] = None,
    until: Annotated[datetime.date | None, Query(alias="to")] = None,
) -> StatsOut:
    """The queue now (counts, ages, rates per kind, subject and layer) and reviewer
    throughput over the window (default the last 30 days)."""
    try:
        window = Window.of(since, until)
    except BadQuery as exc:
        raise _error(exc) from exc
    groups, reviewers = await review_stats(request.app.state.pool, window, subject)
    return StatsOut(
        window_from=window.start.date(),
        window_to=(window.end - datetime.timedelta(days=1)).date(),
        queue=[
            GroupOut(
                **g.__dict__,
                approve_rate=g.rate(g.approved),
                edit_rate=g.rate(g.edited),
                reject_rate=g.rate(g.rejected),
            )
            for g in groups
        ],
        reviewers=[
            ReviewerOut(**r.__dict__, actions_per_active_hour=r.per_active_hour) for r in reviewers
        ],
    )
