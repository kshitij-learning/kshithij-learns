"""The concept graph over HTTP (baseline §12 `graph`; B10).

Ops and admin run the passes; faculty review what they stage in the Studio (one item per
chapter); admin locks a subject once the P1 gate is met. Runs are API calls, not B07
pipeline steps: the B07 engine runs per manifest node, and the graph is what makes the
nodes (B10 decision 4). Every run is safe to repeat: approved and pending chapters are
skipped without a model call.
"""

from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from kshitij.graph.builder import GraphBuilder, GraphError, Report, StepRun
from kshitij.kernel.auth import Principal, require_roles
from kshitij.kernel.errors import ApiError
from kshitij.kernel.models import StrictModel, Usd
from kshitij.llm.api import to_api_error
from kshitij.llm.types import LlmError
from kshitij.resilience import BulkheadFull, CircuitOpen, TimedOut

router = APIRouter(prefix="/v1/graph", tags=["graph"])
Ops = Annotated[Principal, Depends(require_roles("ops", "admin"))]
Admin = Annotated[Principal, Depends(require_roles("admin"))]
Reader = Annotated[Principal, Depends(require_roles("faculty", "ops", "admin"))]
Subject = Literal["Mathematics", "Physics", "Chemistry"]


class GraphRunIn(StrictModel):
    chapters: list[str] | None = Field(default=None, min_length=1, max_length=40)
    run_cap_usd: Decimal | None = Field(default=None, gt=0)


class PropertiesRunIn(StrictModel):
    run_cap_usd: Decimal | None = Field(default=None, gt=0)


class GraphFlagOut(StrictModel):
    code: str
    field: str
    message: str


class GraphStepOut(StrictModel):
    entity_id: str
    status: Literal["staged", "human", "written", "skipped"]
    reason: str
    item_id: UUID | None
    attempts: int
    cost_usd: Usd
    flags: list[GraphFlagOut]


class GraphRunOut(StrictModel):
    subject: str
    steps: list[GraphStepOut]
    cost_usd: Usd


class GraphChapterOut(StrictModel):
    chapter_id: str
    name: str
    grade: int
    number: int
    order: int
    state: str
    item_id: str | None
    reason_code: str | None
    edges: str
    edges_item_id: str | None
    topic_groups: int
    subtopics: int
    concepts: int


class UncoveredUnitOut(StrictModel):
    unit: str
    title: str
    lines: str


class GraphReportOut(StrictModel):
    subject: str
    locked: bool
    chapters: list[GraphChapterOut]
    uncovered_units: list[UncoveredUnitOut]
    concepts: int
    approved_concepts: int
    ext_nodes: int
    edges: int
    missing_phrasing: int
    cbse_only: int
    stale_citations: int
    sources: dict[str, str]
    sources_match_cut: bool
    cost_usd: Usd


def _builder(request: Request) -> GraphBuilder:
    return request.app.state.graph  # type: ignore[no-any-return]


def _run(subject: str, steps: list[StepRun]) -> GraphRunOut:
    return GraphRunOut(
        subject=subject,
        steps=[
            GraphStepOut(
                entity_id=s.entity_id,
                status=s.status,  # type: ignore[arg-type]  # StepRun's statuses
                reason=s.reason,
                item_id=s.item_id,
                attempts=len(s.outcome.attempts) if s.outcome else 0,
                cost_usd=s.cost_usd,
                flags=[
                    GraphFlagOut(code=f["code"], field=str(f["field"]), message=f["message"])
                    for f in s.flags
                ],
            )
            for s in steps
        ],
        cost_usd=sum((s.cost_usd for s in steps), Decimal(0)),
    )


def _report(report: Report) -> GraphReportOut:
    return GraphReportOut(
        subject=report.subject,
        locked=report.locked,
        chapters=[
            GraphChapterOut(
                chapter_id=s.chapter.chapter_id,
                name=s.chapter.name,
                grade=s.chapter.grade,
                number=s.chapter.number,
                order=s.chapter.order,
                state="excluded" if s.excluded else s.state,
                item_id=s.item_id,
                reason_code=s.reason_code,
                edges=s.edges,
                edges_item_id=s.edges_item,
                topic_groups=s.nodes.get(3, 0),
                subtopics=s.nodes.get(4, 0),
                concepts=s.nodes.get(5, 0),
            )
            for s in report.chapters
        ],
        uncovered_units=[UncoveredUnitOut(**u) for u in report.uncovered_units],
        concepts=report.concepts,
        approved_concepts=report.approved_concepts,
        ext_nodes=report.ext_nodes,
        edges=report.edges,
        missing_phrasing=report.missing_phrasing,
        cbse_only=report.cbse_only,
        stale_citations=report.stale_citations,
        sources=report.sources,
        sources_match_cut=report.sources_match_cut,
        cost_usd=report.cost_usd,
    )


def _error(exc: Exception) -> ApiError:
    if isinstance(exc, GraphError):
        detail = str(exc) + (": " + "; ".join(exc.problems) if exc.problems else "")
        return ApiError(exc.status, exc.code, detail)
    return to_api_error(exc)


FAILURES = (GraphError, LlmError, CircuitOpen, BulkheadFull, TimedOut)


@router.get("/{subject}", response_model=GraphReportOut)
async def report(subject: Subject, request: Request, _: Reader) -> GraphReportOut:
    """Each chapter's state, the counts, the JEE units no node cites yet, citations to an
    older source text, and what the graph has cost so far."""
    try:
        return _report(await _builder(request).report(subject))
    except GraphError as exc:
        raise _error(exc) from exc


@router.post("/{subject}/hierarchy", response_model=GraphRunOut)
async def hierarchy(
    subject: Subject, request: Request, _: Ops, body: GraphRunIn | None = None
) -> GraphRunOut:
    """Pass 1: build each chapter's topic groups, subtopics and concepts (all chapters, or
    those listed), each node citing its source lines, and stage each for faculty review."""
    body = body or GraphRunIn()
    try:
        steps = await _builder(request).hierarchy(subject, body.chapters, body.run_cap_usd)
    except FAILURES as exc:
        raise _error(exc) from exc
    return _run(subject, steps)


@router.post("/{subject}/properties", response_model=GraphRunOut)
async def properties(
    subject: Subject, request: Request, _: Ops, body: PropertiesRunIn | None = None
) -> GraphRunOut:
    """Pass 2: typical question phrasings for approved concepts that have none."""
    body = body or PropertiesRunIn()
    try:
        steps = await _builder(request).properties(subject, body.run_cap_usd)
    except FAILURES as exc:
        raise _error(exc) from exc
    return _run(subject, steps)


@router.post("/{subject}/edges", response_model=GraphRunOut)
async def edges(
    subject: Subject, request: Request, _: Ops, body: GraphRunIn | None = None
) -> GraphRunOut:
    """Pass 3: prerequisite edges into each approved chapter, staged per chapter. Needs every
    chapter approved or rejected as off-syllabus (409 `hierarchy_not_approved`)."""
    body = body or GraphRunIn()
    try:
        steps = await _builder(request).edges(subject, body.chapters, body.run_cap_usd)
    except FAILURES as exc:
        raise _error(exc) from exc
    return _run(subject, steps)


@router.post("/{subject}/lock", response_model=GraphReportOut)
async def lock(subject: Subject, request: Request, principal: Admin) -> GraphReportOut:
    """The P1 gate, then the manifest lock. Refused with every unmet condition named (409
    `gate_not_met`)."""
    try:
        return _report(await _builder(request).lock(subject, principal.user_id))
    except FAILURES as exc:
        raise _error(exc) from exc
