"""Runs, the worker endpoint and the manifest over HTTP (baseline §12; B07).

POST /v1/runs (with Idempotency-Key), GET /v1/runs, GET /v1/runs/{id},
POST /v1/runs/{id}/pause|resume: ops and admin. POST /v1/steps/{id}/execute: the worker role.
GET /v1/manifest and /v1/manifest/{concept_id}/layers: ops, admin and faculty.
POST /v1/manifest/lock: admin.
"""

import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from pydantic import Field

from kshitij.explain.window import BadQuery, decode_cursor, encode_cursor
from kshitij.kernel.auth import Principal, require_roles
from kshitij.kernel.errors import ApiError
from kshitij.kernel.models import StrictModel, Usd
from kshitij.llm.ledger import Pool
from kshitij.orchestrator.engine import Engine, RunConflict, RunInvalid, UnknownRun
from kshitij.orchestrator.manifest import Manifest, ManifestError
from kshitij.resilience import IdempotencyConflict
from kshitij.resilience.idempotency import Idempotency, fingerprint

router = APIRouter(prefix="/v1", tags=["orchestrator"])
Ops = Annotated[Principal, Depends(require_roles("ops", "admin"))]
Readers = Annotated[Principal, Depends(require_roles("ops", "admin", "faculty"))]
Admin = Annotated[Principal, Depends(require_roles("admin"))]
Worker = Annotated[Principal, Depends(require_roles("worker"))]


def _error(exc: Exception) -> ApiError:
    if isinstance(exc, RunInvalid):
        return ApiError(422, "invalid_run", str(exc))
    if isinstance(exc, RunConflict):
        return ApiError(409, "run_conflict", str(exc))
    if isinstance(exc, (UnknownRun, LookupError)):
        return ApiError(404, "not_found", str(exc))
    if isinstance(exc, IdempotencyConflict):
        return ApiError(409, "idempotency_conflict", str(exc))
    if isinstance(exc, ManifestError):
        return ApiError(409, "manifest_conflict", str(exc))
    if isinstance(exc, BadQuery):
        return ApiError(422, "invalid_query", str(exc))
    raise exc


# --- runs ----------------------------------------------------------------------------------


class RunIn(StrictModel):
    pipeline: str
    subject: str
    chapter: str | None = None
    run_cap_usd: Decimal | None = Field(default=None, gt=0)


class StepNote(StrictModel):
    step_id: UUID
    step: str
    entity_id: str
    state: str
    attempts: int
    last_error: str | None


class RunOut(StrictModel):
    run_id: UUID
    pipeline: str
    subject: str
    chapter: str | None
    state: str
    reason: str | None
    run_cap_usd: Usd | None
    started_by: str
    created_at: datetime.datetime
    updated_at: datetime.datetime
    steps: dict[str, int]  # count per state
    attention: list[StepNote]  # blocked, held and failed steps, at most 50


async def run_view(pool: Pool, run_id: UUID) -> RunOut:
    async with pool.connection() as conn:
        run = await (
            await conn.execute(
                "SELECT run_id, pipeline, subject, chapter, state, reason, run_cap_usd, "
                "started_by, created_at, updated_at FROM pipeline_runs WHERE run_id = %s",
                (run_id,),
            )
        ).fetchone()
        if run is None:
            raise ApiError(404, "not_found", f"no run {run_id}")
        counts = await (
            await conn.execute(
                "SELECT state, count(*) FROM pipeline_steps WHERE run_id = %s GROUP BY state",
                (run_id,),
            )
        ).fetchall()
        notes = await (
            await conn.execute(
                "SELECT step_id, step, entity_id, state, attempts, last_error FROM pipeline_steps "
                "WHERE run_id = %s AND state IN ('blocked', 'budget_hold', 'failed') "
                "ORDER BY stage, topic_group, entity_id, step LIMIT 50",
                (run_id,),
            )
        ).fetchall()
    fields = dict(
        zip(
            (
                "run_id",
                "pipeline",
                "subject",
                "chapter",
                "state",
                "reason",
                "run_cap_usd",
                "started_by",
                "created_at",
                "updated_at",
            ),
            run,
            strict=True,
        )
    )
    return RunOut(
        **fields,
        steps={state: int(n) for state, n in counts},
        attention=[
            StepNote(
                step_id=n[0], step=n[1], entity_id=n[2], state=n[3], attempts=n[4], last_error=n[5]
            )
            for n in notes
        ],
    )


@router.post("/runs", response_model=RunOut, status_code=status.HTTP_201_CREATED)
async def create_run(
    body: RunIn,
    request: Request,
    principal: Ops,
    idempotency_key: Annotated[str | None, Header(max_length=200)] = None,
) -> RunOut:
    """Start a pipeline run over a locked manifest. A repeated Idempotency-Key returns the
    first run instead of starting another."""
    engine: Engine = request.app.state.engine

    async def start() -> str:
        run_id = await engine.create_run(
            body.pipeline, body.subject, principal.user_id, body.chapter, body.run_cap_usd
        )
        return str(run_id)

    try:
        if idempotency_key is None:
            run_id = await start()
        else:
            idempotency: Idempotency = request.app.state.idempotency
            run_id = await idempotency.run(
                f"{principal.user_id}:POST /v1/runs:{idempotency_key}",
                fingerprint(body.model_dump(mode="json")),
                start,
            )
    except (RunInvalid, IdempotencyConflict) as exc:
        raise _error(exc) from exc
    return await run_view(request.app.state.pool, UUID(run_id))


RunState = Literal[
    "running", "blocked", "paused", "budget_hold", "failed", "succeeded", "cancelled"
]


class RunLine(StrictModel):
    run_id: UUID
    pipeline: str
    subject: str
    chapter: str | None
    state: RunState
    reason: str | None
    run_cap_usd: Usd | None
    spent_usd: Usd
    started_by: str
    created_at: datetime.datetime
    updated_at: datetime.datetime


class RunsOut(StrictModel):
    runs: list[RunLine]
    next_cursor: str | None


@router.get("/runs", response_model=RunsOut)
async def list_runs(
    request: Request,
    _: Ops,
    state: RunState | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
) -> RunsOut:
    """Pipeline runs, newest first, each with what its model calls have cost (B44)."""
    try:
        after = decode_cursor(cursor) or {}
        at = datetime.datetime.fromisoformat(after["at"]) if after else None
        last = UUID(after["id"]) if after else None
    except (BadQuery, KeyError, TypeError, ValueError) as exc:
        raise ApiError(422, "invalid_query", "invalid cursor") from exc
    async with request.app.state.pool.connection() as conn:
        rows = await (
            await conn.execute(
                "SELECT r.run_id, r.pipeline, r.subject, r.chapter, r.state, r.reason, "
                "r.run_cap_usd, (SELECT coalesce(sum(c.cost_usd), 0) FROM llm_calls c "
                "  WHERE c.run_id = r.run_id::text), r.started_by, r.created_at, r.updated_at "
                "FROM pipeline_runs r "
                "WHERE (%(state)s::text IS NULL OR r.state = %(state)s) "
                "AND (%(at)s::timestamptz IS NULL "
                "     OR (r.created_at, r.run_id) < (%(at)s, %(last)s::uuid)) "
                "ORDER BY r.created_at DESC, r.run_id DESC LIMIT %(limit)s",
                {"state": state, "at": at, "last": last, "limit": limit + 1},
            )
        ).fetchall()
    names = list(RunLine.model_fields)
    runs = [RunLine(**dict(zip(names, row, strict=True))) for row in rows[:limit]]
    more = len(rows) > limit
    end = {"at": runs[-1].created_at.isoformat(), "id": str(runs[-1].run_id)} if more else None
    return RunsOut(runs=runs, next_cursor=encode_cursor(end) if end else None)


@router.get("/runs/{run_id}", response_model=RunOut)
async def get_run(run_id: UUID, request: Request, _: Ops) -> RunOut:
    return await run_view(request.app.state.pool, run_id)


@router.post("/runs/{run_id}/pause", response_model=RunOut)
async def pause_run(run_id: UUID, request: Request, _: Ops) -> RunOut:
    """Stop queuing new steps; steps already running finish."""
    try:
        await request.app.state.engine.pause(run_id)
    except (RunConflict, UnknownRun) as exc:
        raise _error(exc) from exc
    return await run_view(request.app.state.pool, run_id)


class ResumeIn(StrictModel):
    run_cap_usd: Decimal | None = Field(default=None, gt=0)


@router.post("/runs/{run_id}/resume", response_model=RunOut)
async def resume_run(
    run_id: UUID, request: Request, _: Ops, body: ResumeIn | None = None
) -> RunOut:
    """Re-check blocked steps, release a budget hold (optionally with a new cap) and retry
    failed steps."""
    try:
        await request.app.state.engine.resume(run_id, body.run_cap_usd if body else None)
    except (RunConflict, UnknownRun) as exc:
        raise _error(exc) from exc
    return await run_view(request.app.state.pool, run_id)


class ExecuteOut(StrictModel):
    step_id: UUID
    state: str


@router.post("/steps/{step_id}/execute", response_model=ExecuteOut)
async def execute_step(step_id: UUID, request: Request, _: Worker) -> ExecuteOut:
    """Called by the queue. Idempotent: a step that is not waiting to run is left alone and
    its state returned with 200, so the queue stops redelivering."""
    try:
        state = await request.app.state.engine.execute(step_id)
    except UnknownRun as exc:
        raise _error(exc) from exc
    return ExecuteOut(step_id=step_id, state=state)


# --- manifest ------------------------------------------------------------------------------


class NodeOut(StrictModel):
    concept_id: str
    subject: str
    chapter: str
    topic_group: str
    position: int


class LockOut(StrictModel):
    subject: str
    locked_at: datetime.datetime
    locked_by: str
    nodes: int


class ManifestNodeOut(NodeOut):
    layers: dict[str, str] | None = None  # layer -> state, with ?layers=true (B41)


class ManifestOut(StrictModel):
    nodes: list[ManifestNodeOut]
    locks: dict[str, LockOut | None]
    next_cursor: str | None


@router.get("/manifest", response_model=ManifestOut)
async def get_manifest(
    request: Request,
    _: Readers,
    subject: str | None = None,
    chapter: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    cursor: str | None = None,
    layers: bool = False,
) -> ManifestOut:
    """The node list, a page at a time. `layers=true` adds each node's layer states, for the
    Studio's manifest board."""
    manifest = Manifest(request.app.state.pool)
    try:
        nodes, locks, next_cursor = await manifest.nodes(subject, chapter, limit, cursor)
    except BadQuery as exc:
        raise _error(exc) from exc
    states = await manifest.layer_states([n.concept_id for n in nodes]) if layers else {}
    return ManifestOut(
        nodes=[
            ManifestNodeOut(**n.__dict__, layers=states.get(n.concept_id) if layers else None)
            for n in nodes
        ],
        locks={s: LockOut(**lock.__dict__) if lock else None for s, lock in locks.items()},
        next_cursor=next_cursor,
    )


class LayerOut(StrictModel):
    layer: str
    state: str
    updated_by: str
    updated_at: datetime.datetime


class NodeLayersOut(StrictModel):
    node: NodeOut
    layers: list[LayerOut]


@router.get("/manifest/{concept_id}/layers", response_model=NodeLayersOut)
async def get_layers(concept_id: str, request: Request, _: Readers) -> NodeLayersOut:
    try:
        node, layers = await Manifest(request.app.state.pool).layers(concept_id)
    except LookupError as exc:
        raise _error(exc) from exc
    return NodeLayersOut(
        node=NodeOut(**node.__dict__), layers=[LayerOut(**layer.__dict__) for layer in layers]
    )


class LockIn(StrictModel):
    subject: str


@router.post("/manifest/lock", response_model=LockOut)
async def lock_manifest(
    body: LockIn, request: Request, response: Response, principal: Admin
) -> LockOut:
    """Freeze a subject's node list; layer runs start only from a locked manifest."""
    try:
        lock = await Manifest(request.app.state.pool).lock(body.subject, principal.user_id)
    except ManifestError as exc:
        raise _error(exc) from exc
    response.headers["Cache-Control"] = "no-store"
    return LockOut(**lock.__dict__)
