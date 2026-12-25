"""The tutor's tools (baseline §6.3, §6.5; B32): typed, read-only, defined once.

Each tool is a Pydantic input, a function over the same service layer the API uses, a role
and a read/write flag. No tool takes a student id: every call runs in the signed-in
student's own transaction as `student_api_role`, so row-level security puts another
student's rows out of reach whatever the model asks for (§6.3 "identity is never a tool
argument"). Every result carries the content `ids` it holds; the tutor may cite only those.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from kshitij.content.cards import parse_card
from kshitij.kernel.models import StrictModel
from kshitij.llm.types import ToolSpec
from kshitij.practice import gap_store, store
from kshitij.practice.content import Conn, ContentCache

ConceptId = str


@dataclass(frozen=True)
class Context:
    """What every tool may use: the student's transaction, the live versions, the cache."""

    conn: Conn
    student_id: UUID
    versions: tuple[str, ...]
    cache: ContentCache


Result = dict[str, Any]

# Publishing a release publishes its concepts, before (or after) the chapter is live. A concept
# under a released chapter is found only while that chapter is live (B48); one under no released
# chapter, such as a subject, always is.
UNDER = (
    "WITH RECURSIVE under AS (SELECT scope_id AS concept_id, "
    "version_id = ANY(%(versions)s) AS live FROM content_versions "
    "WHERE scope_id IS NOT NULL AND state = 'published' "
    "UNION SELECT n.concept_id, u.live FROM concept_nodes n JOIN under u "
    "ON n.parent_id = u.concept_id) "
)
IS_LIVE = "coalesce((SELECT bool_or(u.live) FROM under u WHERE u.concept_id = c.concept_id), true)"


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input: type[BaseModel]
    run: Callable[[Context, Any], Awaitable[Result]]
    role: str = "student"
    read_only: bool = True

    def spec(self) -> ToolSpec:
        return ToolSpec(self.name, self.description, self.input.model_json_schema())


class NoInput(StrictModel):
    pass


class RecentIn(StrictModel):
    limit: int = Field(default=5, ge=1, le=10)


class AnswerIn(StrictModel):
    answer_id: int = Field(ge=1)


class ConceptIn(StrictModel):
    concept_id: ConceptId = Field(pattern=r"^[A-Z][A-Z0-9_.]{2,80}$")


class SearchIn(StrictModel):
    query: str = Field(min_length=2, max_length=80)


class MisconceptionIn(StrictModel):
    misconception_id: str = Field(pattern=r"^[A-Z][A-Z0-9_.]{2,80}$")


def card_summary(card: dict[str, Any]) -> dict[str, Any]:
    out = {"card_type": card["card_type"], "concept": card["concept_name"]}
    if card.get("misconception_id"):
        out["misconception_id"] = card["misconception_id"]
    return out


async def recent_reports(ctx: Context, args: RecentIn) -> Result:
    reports = []
    for row in await store.recent_answers(ctx.conn, ctx.student_id, args.limit):
        question, _ = await ctx.cache.question(ctx.conn, row.content_version, row.question_id)
        stored = question.card(row.card_id) if question else None
        reports.append(
            {
                "id": f"answer:{row.answer_id}",
                "question_id": row.question_id,
                "is_correct": row.is_correct,
                "answered_at": row.answered_at.isoformat(),
                "card": card_summary(stored.card.model_dump(mode="json")) if stored else None,
            }
        )
    return {"reports": reports, "ids": [r["id"] for r in reports]}


async def report_card(ctx: Context, args: AnswerIn) -> Result:
    row = await store.answer(ctx.conn, args.answer_id)
    if row is None:
        return {"error": "no such answer of yours", "ids": []}
    if row.chapter_test_id is not None:
        test = await store.get_test(ctx.conn, row.chapter_test_id)
        if test is not None and test.finished_at is None:
            return {"error": "this answer is in a chapter test that is not finished", "ids": []}
    question, _ = await ctx.cache.question(ctx.conn, row.content_version, row.question_id)
    stored = question.card(row.card_id) if question else None
    ids = [f"answer:{row.answer_id}"]
    if stored:
        ids.append(f"card:{stored.card_id}")
    return {
        "id": f"answer:{row.answer_id}",
        "question": question.text if question else None,
        "your_answer": row.numeric_answer
        or next((o.label for o in question.options if o.option_id == row.option_id), None)
        if question
        else None,
        "is_correct": row.is_correct,
        "correct_answer": question.key if question else None,
        "card_id": f"card:{stored.card_id}" if stored else None,
        "card": stored.card.model_dump(mode="json", exclude={"probe"}) if stored else None,
        "ids": ids,
    }


async def concept_cards(ctx: Context, concept_id: str) -> list[dict[str, Any]]:
    rows = await (
        await ctx.conn.execute(
            "SELECT card FROM diagnostic_cards WHERE content_version = ANY(%s) AND concept_id = %s",
            (list(ctx.versions), concept_id),
        )
    ).fetchall()
    return [parse_card(r[0]).model_dump(mode="json") for r in rows]


async def concept_summary(ctx: Context, args: ConceptIn) -> Result:
    node = await (
        await ctx.conn.execute(
            f"{UNDER} SELECT c.name, p.concept_id, p.name FROM concept_nodes c "  # noqa: S608
            "LEFT JOIN concept_nodes p ON p.concept_id = c.parent_id "
            f"WHERE c.concept_id = %(concept)s AND {IS_LIVE}",
            {"versions": list(ctx.versions), "concept": args.concept_id},
        )
    ).fetchone()
    if node is None:
        return {"error": f"no concept {args.concept_id}", "ids": []}
    beliefs: dict[str, str] = {}
    for card in await concept_cards(ctx, args.concept_id):
        if card["card_type"] == "misconception":
            beliefs.setdefault(card["misconception_id"], card["root_belief"])
        for m in card.get("top_misconceptions", []):
            beliefs.setdefault(m["misconception_id"], m["statement"])
    return {
        "id": f"concept:{args.concept_id}",
        "name": node[0],
        "part_of": {"concept_id": node[1], "name": node[2]} if node[1] else None,
        "common_misconceptions": [
            {"id": f"misconception:{k}", "belief": v} for k, v in sorted(beliefs.items())
        ],
        "ids": [f"concept:{args.concept_id}", *(f"misconception:{k}" for k in sorted(beliefs))],
    }


async def gap_profile(ctx: Context, args: NoInput) -> Result:
    gaps = await gap_store.profile(ctx.conn, ctx.student_id, None, 3)
    return {
        "gaps": [
            {
                "id": f"gap:{g.concept_id}",
                "concept": g.concept_name,
                "gap_probability": round(g.profile.mean, 2),
                "confirmed": g.profile.confirmed,
                "evidence_count": g.profile.attempts,
                "latest": [e.event for e in g.evidence],
            }
            for g in gaps
        ],
        "ids": [f"gap:{g.concept_id}" for g in gaps],
    }


async def prerequisites(ctx: Context, args: ConceptIn) -> Result:
    hints: dict[str, dict[str, str]] = {}
    for card in await concept_cards(ctx, args.concept_id):
        for h in card.get("prereq_hints", []):
            hints.setdefault(h["concept_id"], {"name": h["name"], "why": h["why"]})
    return {
        "concept": f"concept:{args.concept_id}",
        "prerequisites": [{"id": f"concept:{k}", **v} for k, v in sorted(hints.items())],
        "ids": [f"concept:{args.concept_id}", *(f"concept:{k}" for k in sorted(hints))],
    }


async def search_concepts(ctx: Context, args: SearchIn) -> Result:
    rows = await (
        await ctx.conn.execute(
            f"{UNDER} SELECT c.concept_id, c.name FROM concept_nodes c "  # noqa: S608
            f"WHERE c.name ILIKE %(name)s AND {IS_LIVE} ORDER BY c.level, c.name LIMIT 8",
            {"versions": list(ctx.versions), "name": f"%{args.query}%"},
        )
    ).fetchall()
    found = [{"id": f"concept:{r[0]}", "concept_id": str(r[0]), "name": str(r[1])} for r in rows]
    return {"concepts": found, "ids": [c["id"] for c in found]}


async def probe(ctx: Context, args: MisconceptionIn) -> Result:
    """The probe for a misconception, without its key: the tutor may explain what it
    checks, never give away the answer."""
    row = await (
        await ctx.conn.execute(
            "SELECT card->'probe' FROM diagnostic_cards WHERE content_version = ANY(%s) "
            "AND misconception_id = %s AND card ? 'probe' LIMIT 1",
            (list(ctx.versions), args.misconception_id),
        )
    ).fetchone()
    if row is None or row[0] is None:
        return {"error": f"no probe for {args.misconception_id}", "ids": []}
    p: dict[str, Any] = dict(row[0])  # type: ignore[call-overload]  # JSONB object
    return {
        "id": f"probe:{p['probe_id']}",
        "checks": f"misconception:{args.misconception_id}",
        "prompt": p["prompt"],
        "options": p["options"],
        "ids": [f"probe:{p['probe_id']}", f"misconception:{args.misconception_id}"],
    }


TOOLS: dict[str, Tool] = {
    t.name: t
    for t in (
        Tool(
            "get_my_recent_reports",
            "The student's most recent answers, newest first: right or wrong, and the kind "
            "of card each wrong answer got.",
            RecentIn,
            recent_reports,
        ),
        Tool(
            "get_report_card",
            "One of the student's answers with its full report card: what they calculated, "
            "the belief behind it and the fix, or the solution path.",
            AnswerIn,
            report_card,
        ),
        Tool(
            "get_concept_summary",
            "A concept's name, where it sits, and the misconceptions students commonly hold "
            "about it.",
            ConceptIn,
            concept_summary,
        ),
        Tool(
            "get_my_gap_profile",
            "The student's gap profile: for each concept, how likely a gap is, whether it is "
            "confirmed, and what moved it lately.",
            NoInput,
            gap_profile,
        ),
        Tool(
            "get_prerequisites",
            "The concepts worth revisiting before this one, and why.",
            ConceptIn,
            prerequisites,
        ),
        Tool(
            "search_concepts",
            "Find concepts by name, to turn a student's words into a concept id.",
            SearchIn,
            search_concepts,
        ),
        Tool(
            "get_probe",
            "The 30-second check for a misconception: what it asks (never its answer). Takes "
            "a misconception id, as the student's recent answers or report cards name it.",
            MisconceptionIn,
            probe,
        ),
    )
}


async def call(ctx: Context, name: str, args: dict[str, Any]) -> Result:
    """Run one tool; an unknown tool or bad arguments come back as an error result for the
    model to read, never as an exception."""
    tool = TOOLS.get(name)
    if tool is None:
        return {"error": f"no tool {name}", "ids": []}
    try:
        parsed = tool.input.model_validate(args)
    except ValueError as exc:
        return {"error": f"bad arguments: {exc}"[:300], "ids": []}
    return await tool.run(ctx, parsed)
