"""The assistants' tools (baseline §6.5; B33): typed, read-only, over the service layer the
Studio and the Ops Console use.

Each tool names the roles that may use it, the same as its HTTP route. There is no write tool,
and approval stays a person's action in the Studio. No tool calls a model, so an assistant
cannot spend the build budget, and none returns anything about a student.
"""

import datetime
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal
from uuid import UUID

from pydantic import Field
from pydantic_core import to_jsonable_python

from kshitij.explain.costs import Costs
from kshitij.explain.decisions import Decisions
from kshitij.explain.window import Window
from kshitij.kernel.auth import Role
from kshitij.kernel.errors import ApiError
from kshitij.kernel.models import StrictModel
from kshitij.llm.ledger import Pool
from kshitij.orchestrator.api import run_view
from kshitij.orchestrator.manifest import Manifest
from kshitij.review.queue import ReviewQueue

READERS: frozenset[Role] = frozenset({"faculty", "ops", "admin"})
OPS: frozenset[Role] = frozenset({"ops", "admin"})
CONCEPT = r"^[A-Z][A-Z0-9_.]{1,120}$"


@dataclass(frozen=True)
class Services:
    pool: Pool
    review: ReviewQueue


Result = dict[str, Any]


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input: type[StrictModel]
    run: Callable[[Services, Any], Awaitable[Result]]
    roles: frozenset[Role]


class LayersIn(StrictModel):
    chapter_id: str = Field(pattern=CONCEPT, description="For example MAT.SEQ_SERIES")


class QueueIn(StrictModel):
    subject: str | None = Field(default=None, max_length=40)
    layer: str | None = Field(default=None, max_length=20)
    limit: int = Field(default=20, ge=1, le=50)


class RunIn(StrictModel):
    run_id: UUID


class CostIn(StrictModel):
    since: datetime.date | None = Field(default=None, description="UTC day; default 30 days ago")
    until: datetime.date | None = Field(default=None, description="UTC day, inclusive")
    by: Literal["task", "model", "day", "service", "run", "status"] = "task"


class EntityIn(StrictModel):
    entity: str = Field(
        max_length=300, description="'<type>:<id>', for example content_versions:mat-conics-v4"
    )


class SearchIn(StrictModel):
    query: str = Field(min_length=2, max_length=80)


class ConceptIn(StrictModel):
    concept_id: str = Field(pattern=CONCEPT)


async def layer_status(s: Services, args: LayersIn) -> Result:
    manifest = Manifest(s.pool)
    nodes, _, more = await manifest.nodes(None, args.chapter_id, 200, None)
    if not nodes:
        raise LookupError(f"no chapter {args.chapter_id}")
    states = await manifest.layer_states([n.concept_id for n in nodes])
    concepts = [{"concept_id": n.concept_id, "layers": states.get(n.concept_id)} for n in nodes]
    return {"chapter_id": args.chapter_id, "concepts": concepts, "truncated": more is not None}


async def review_queue(s: Services, args: QueueIn) -> Result:
    """What is waiting, never the draft: reading and deciding it belong in the Studio."""
    items, more = await s.review.items(subject=args.subject, layer=args.layer, limit=args.limit)
    keys = ("item_id", "kind", "subject", "layer", "concept_id", "entity_type", "entity_id")
    waiting = [
        {k: getattr(i, k) for k in keys} | {"created_at": i.created_at, "flags": len(i.flags)}
        for i in items
    ]
    return {"pending": waiting, "truncated": more is not None}


async def run_status(s: Services, args: RunIn) -> Result:
    return (await run_view(s.pool, args.run_id)).model_dump()


async def cost_summary(s: Services, args: CostIn) -> Result:
    window = Window.of(args.since, args.until)
    costs = Costs(s.pool)
    groups, more = await costs.by(args.by, window, limit=50)
    return {
        "from": window.start,
        "to": window.end,
        "totals": await costs.summary(window),
        f"by_{args.by}": [
            {"key": g.key, "calls": g.totals.calls, "cost_usd": g.totals.cost_usd} for g in groups
        ],
        "truncated": more is not None,
    }


async def explain_decision(s: Services, args: EntityIn) -> Result:
    found = await Decisions(s.pool).explain(args.entity)
    return {
        "entity": args.entity,
        "cost_usd": found.cost_usd,
        "decisions": [
            {
                "depth": depth,
                "kind": d.kind,
                "entity": f"{d.entity_type}:{d.entity_id}",
                "outcome": d.outcome,
                "reason": d.reason,
                "actor": d.actor,
                "rested_on": d.inputs_ref,
                "created_at": d.created_at,
            }
            for depth, d in found.decisions[:50]
        ],
        "truncated": found.truncated or len(found.decisions) > 50,
    }


async def search_concepts(s: Services, args: SearchIn) -> Result:
    """By name or id. Meaning-based search calls the embedding model, so it is not used here."""
    text = args.query.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
    async with s.pool.connection() as conn:
        rows = await (
            await conn.execute(
                "SELECT concept_id, name, subject, level FROM concept_nodes "
                "WHERE name ILIKE %(q)s OR concept_id ILIKE %(q)s ORDER BY level, name LIMIT 20",
                {"q": f"%{text}%"},
            )
        ).fetchall()
    keys = ("concept_id", "name", "subject", "level")
    return {"concepts": [dict(zip(keys, r, strict=True)) for r in rows]}


async def get_concept(s: Services, args: ConceptIn) -> Result:
    async with s.pool.connection() as conn:
        node = await (
            await conn.execute(
                "SELECT concept_id, name, subject, level, parent_id FROM concept_nodes "
                "WHERE concept_id = %s",
                (args.concept_id,),
            )
        ).fetchone()
        if node is None:
            raise LookupError(f"no concept {args.concept_id}")
        children = await (
            await conn.execute(
                "SELECT concept_id, name FROM concept_nodes WHERE parent_id = %s ORDER BY name",
                (args.concept_id,),
            )
        ).fetchall()
        edges = await (
            await conn.execute(
                "SELECT n.concept_id, n.name FROM concept_edges e "
                "JOIN concept_nodes n ON n.concept_id = e.from_concept_id "
                "WHERE e.to_concept_id = %s AND e.edge_type = 'prerequisite' ORDER BY n.name",
                (args.concept_id,),
            )
        ).fetchall()
    keys = ("concept_id", "name", "subject", "level", "parent_id")
    return dict(zip(keys, node, strict=True)) | {
        "children": [{"concept_id": r[0], "name": r[1]} for r in children],
        "prerequisites": [{"concept_id": r[0], "name": r[1]} for r in edges],
    }


TOOLS: dict[str, Tool] = {
    t.name: t
    for t in (
        Tool(
            "get_layer_status",
            "A chapter's concepts and how far each content layer has got.",
            LayersIn,
            layer_status,
            READERS,
        ),
        Tool(
            "get_review_queue",
            "What is waiting for faculty review, oldest first. Names the items only; they are "
            "read and decided in the Studio.",
            QueueIn,
            review_queue,
            READERS,
        ),
        Tool(
            "get_run_status",
            "One pipeline run: its state, step counts, and the steps that need attention.",
            RunIn,
            run_status,
            OPS,
        ),
        Tool(
            "get_cost_summary",
            "What model calls cost in a window, in total and broken down one way.",
            CostIn,
            cost_summary,
            OPS,
        ),
        Tool(
            "explain_decision",
            "Why a record is as it is: its decisions, what they rested on, and their cost.",
            EntityIn,
            explain_decision,
            READERS,
        ),
        Tool(
            "search_concepts",
            "Find concepts by part of their name or id.",
            SearchIn,
            search_concepts,
            READERS,
        ),
        Tool(
            "get_concept",
            "A concept's place in the graph: parent, children and prerequisites.",
            ConceptIn,
            get_concept,
            READERS,
        ),
    )
}


def allowed(roles: frozenset[str]) -> list[Tool]:
    return [t for t in TOOLS.values() if t.roles & roles]


async def call(
    services: Services, roles: frozenset[str], name: str, args: dict[str, Any]
) -> Result:
    """Run one tool as someone with these roles. ToolRefused says what the caller did wrong."""
    tool = next((t for t in allowed(roles) if t.name == name), None)
    if tool is None:  # one answer for "does not exist" and "not yours"
        raise ToolRefused(f"no tool {name} for this account")
    try:
        parsed = tool.input.model_validate(args)
    except ValueError as exc:
        raise ToolRefused(f"bad arguments: {exc}"[:500]) from exc
    try:
        result = await tool.run(services, parsed)
    except (ApiError, LookupError, ValueError) as exc:  # BadQuery is a ValueError
        raise ToolRefused(str(exc)) from exc
    data: Result = to_jsonable_python(result)
    return data


class ToolRefused(Exception):
    """An answer the assistant should read, not a server fault."""
