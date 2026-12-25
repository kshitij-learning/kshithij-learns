"""Option -> misconception matching for past-paper questions (baseline §15.5 B25; C2, C4).

Decided with the owner on 11 Dec 2026 (baseline v0.40):

- **One call per question** on the reason tier (Gemini 3.8 Flash, doc 02 §3.5), for all its
  wrong options at once, against the question's concept's approved misconceptions and their
  L6+7 templates.
- **Three outcomes per wrong option** (C4): a `misconception` only with confidence of at least
  0.75 (doc 02 §3.5: be conservative); an `execution_slip` from a fixed starter list of
  subject-agnostic slips (`SLIPS`, doc 02 §5.1), which must not move a gap profile; else
  `unmapped`, which gets a concept fallback card.
- **Parameter extraction** happens in the same call: for a misconception, the model writes the
  wrong calculation with this question's numbers (the card's "what you calculated") and the
  template slots' values here.
- **Faculty review one item per question** (`option_match`); approval writes
  `option_diagnoses` and mirrors the misconception into `question_options.misconception_id`.
"""

import asyncio
import datetime
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import Field

from kshitij.build.contract import Context, Contract, Target, Violation
from kshitij.build.loop import BuildLoop
from kshitij.content.cards import balanced_latex, garbled
from kshitij.kernel.models import StrictModel
from kshitij.layers.base import LayerError, flag
from kshitij.llm.gateway import Gateway
from kshitij.llm.ledger import Pool
from kshitij.review.model import Conn, Draft, Item, ReviewError, ReviewKind
from kshitij.review.queue import ReviewQueue

KIND = "option_match"
ENTITY = "questions"
TIER: Literal["reason"] = "reason"
THRESHOLD = 0.75
# Careless slips, not wrong beliefs (doc 02 §5.1: "skipped multiplier, miscounted enumeration,
# sign slip"); a starter list the owner saw in the PR. Adding one is a code change.
SLIPS: dict[str, str] = {
    "sign_error": "A sign slipped in one step",
    "arithmetic_slip": "An arithmetic slip in a calculation",
    "skipped_multiplier": "A factor or multiplier was left out",
    "miscounted_enumeration": "Cases were miscounted",
    "copied_value_wrong": "A given value was copied wrongly",
    "dropped_term": "A term was dropped while simplifying",
    "inverted_fraction": "A fraction was turned upside down",
    "power_or_root_slip": "A square, power or root was taken wrongly",
    "stopped_one_step_early": "The answer stops one step before the end",
    "wrong_quantity_answered": "A different quantity from the one asked was given",
}
Label = Literal["A", "B", "C", "D"]


class Value(StrictModel):
    slot: str = Field(min_length=1, max_length=40)
    value: str = Field(min_length=1, max_length=60)


class Diagnosis(StrictModel):
    label: Label
    kind: Literal["misconception", "execution_slip", "unmapped"]
    misconception_id: str = Field(default="", max_length=120)
    distractor_template_id: str = Field(default="", max_length=140)
    slip_pattern: str = Field(default="", max_length=60)
    confidence: float = Field(ge=0, le=1)
    reasoning: str = Field(min_length=10, max_length=600)
    what_you_calculated: str = Field(default="", max_length=800)
    params: list[Value] = Field(default_factory=list, max_length=8)
    what_happened: str = Field(default="", max_length=600)
    correct_step: str = Field(default="", max_length=600)


class OptionMatch(StrictModel):
    question_id: str = Field(min_length=1, max_length=80)
    options: list[Diagnosis] = Field(min_length=1, max_length=4)


@dataclass(frozen=True)
class Known:
    """What a question's options may be matched to: its concept's approved misconceptions,
    and each approved L6+7 template's misconception and slots."""

    wrong: list[str]
    misconceptions: set[str]
    templates: dict[str, tuple[str, list[str]]]


def _v(rule: str, field: str, message: str) -> list[Violation]:
    return [Violation(rule, field, message)]


def question_named(question_id: str) -> Any:
    def rule(data: dict[str, Any]) -> list[Violation]:
        if data["question_id"] == question_id:
            return []
        return _v("question_named", "question_id", f"must be {question_id!r}")

    return rule


def outcome(data: dict[str, Any]) -> list[Violation]:
    """Each kind carries its own fields and only those; a misconception needs the threshold."""
    found: list[Violation] = []
    for i, d in enumerate(data["options"]):
        field = f"options[{i}]"
        mine = d["kind"] == "misconception"
        slip = d["kind"] == "execution_slip"
        if mine and d["confidence"] < THRESHOLD:
            found += _v("threshold", f"{field}.confidence", f"below {THRESHOLD}: mark it unmapped")
        if mine != bool(d["misconception_id"]) or mine != bool(d["what_you_calculated"]):
            found += _v("fields", field, "a misconception needs misconception_id and "
                        "what_you_calculated; other kinds leave them empty")  # fmt: skip
        if not mine and (d["distractor_template_id"] or d["params"]):
            found += _v("fields", field, "only a misconception names a template and its values")
        filled = bool(d["slip_pattern"]) and bool(d["what_happened"]) and bool(d["correct_step"])
        if slip != filled or (not slip and (d["what_happened"] or d["correct_step"])):
            found += _v("fields", field, "an execution slip needs slip_pattern, what_happened "
                        "and correct_step; other kinds leave them empty")  # fmt: skip
        if slip and d["slip_pattern"] not in SLIPS:
            found += _v("known_slip", f"{field}.slip_pattern",
                        f"{d['slip_pattern']!r} is not one of {', '.join(SLIPS)}")  # fmt: skip
        for key in ("what_you_calculated", "what_happened", "correct_step"):
            if d[key]:
                try:
                    balanced_latex(d[key])
                except ValueError as exc:
                    found += _v("latex", f"{field}.{key}", str(exc))
        for name in garbled(d, field):
            found += _v("garbled", name, "a LaTeX command lost its backslash; in JSON "
                        "write it with two, such as \\\\times, \\\\frac or \\\\sqrt")  # fmt: skip
    return found


def against(known: Known) -> Any:
    """Every wrong option once, nothing else; misconceptions, templates and slots known."""

    def rule(data: dict[str, Any]) -> list[Violation]:
        labels = [d["label"] for d in data["options"]]
        found = (
            []
            if sorted(labels) == sorted(known.wrong)
            else _v("options", "options",
                    f"diagnose each wrong option {known.wrong} once; got {labels}")
        )  # fmt: skip
        for i, d in enumerate(data["options"]):
            field = f"options[{i}]"
            if d["misconception_id"] and d["misconception_id"] not in known.misconceptions:
                message = f"{d['misconception_id']} is not approved for this concept"
                found += _v("known_misconception", f"{field}.misconception_id", message)
            tid = d["distractor_template_id"]
            if not tid:
                continue
            if tid not in known.templates:
                found += _v("known_template", f"{field}.distractor_template_id",
                            f"{tid} is not an approved template of this concept")  # fmt: skip
                continue
            owner, slots = known.templates[tid]
            if owner != d["misconception_id"]:
                found += _v("known_template", f"{field}.distractor_template_id",
                            f"{tid} belongs to {owner}")  # fmt: skip
            extra = sorted({p["slot"] for p in d["params"]} - set(slots))
            if extra:
                found += _v("slot_match", f"{field}.params",
                            f"{', '.join(extra)} not slots of {tid}")  # fmt: skip
        return found

    return rule


def rules_for(question_id: str, known: Known | None = None) -> tuple[Any, ...]:
    extra = (against(known),) if known is not None else ()
    return (question_named(question_id), outcome, *extra)


def validate(payload: dict[str, Any]) -> list[str]:
    try:
        data = OptionMatch.model_validate(payload).model_dump(mode="json")
    except ValueError as exc:
        return [" ".join(str(exc).split())]
    return [v.text() for rule in rules_for(data["question_id"]) for v in rule(data)]


# --- reads -----------------------------------------------------------------------------------

QUESTIONS = (
    "SELECT q.question_id, q.primary_concept_id, q.subject FROM questions q "
    "WHERE q.primary_concept_id = ANY(%s) AND NOT q.fixture AND q.question_type = 'MCQ' "
    "AND q.status IN ('approved', 'published') AND q.answer_status <> 'pending' "
    "ORDER BY q.primary_concept_id, q.paper_id, q.order_in_paper"
)


async def known_for(conn: Conn, question_id: str, concept_id: str) -> Known:
    wrong = await (
        await conn.execute(
            "SELECT option_label FROM question_options WHERE question_id = %s "
            "AND is_correct IS FALSE ORDER BY option_label",
            (question_id,),
        )
    ).fetchall()
    mis = await (
        await conn.execute(
            "SELECT m.misconception_id FROM misconceptions m JOIN misconception_concept_links l "
            "USING (misconception_id) WHERE l.concept_id = %s AND m.faculty_approved "
            "AND NOT m.fixture",
            (concept_id,),
        )
    ).fetchall()
    rows = await (
        await conn.execute(
            "SELECT d.template_id, d.misconception_id, coalesce(t.parameter_slots, '[]') "
            "FROM distractor_templates d LEFT JOIN question_type_templates t "
            "ON t.template_id = d.question_type_id WHERE d.concept_id = %s "
            "AND d.faculty_approved",
            (concept_id,),
        )
    ).fetchall()
    return Known(
        [str(r[0]) for r in wrong],
        {str(r[0]) for r in mis},
        {str(r[0]): (str(r[1]), [str(s) for s in r[2]]) for r in rows},
    )


async def context_for(conn: Conn, question_id: str, concept_id: str) -> Context:
    q = await (
        await conn.execute(
            "SELECT q.question_text, q.paper_id, q.correct_answer, c.name FROM questions q "
            "JOIN concept_nodes c ON c.concept_id = q.primary_concept_id "
            "WHERE q.question_id = %s",
            (question_id,),
        )
    ).fetchone()
    assert q is not None  # noqa: S101 - listed by QUESTIONS
    options = await (
        await conn.execute(
            "SELECT option_label, option_text, is_correct FROM question_options "
            "WHERE question_id = %s ORDER BY option_label",
            (question_id,),
        )
    ).fetchall()
    beliefs = await (
        await conn.execute(
            "SELECT m.misconception_id, m.statement, m.symptom FROM misconceptions m "
            "JOIN misconception_concept_links l USING (misconception_id) WHERE l.concept_id = %s "
            "AND m.faculty_approved AND NOT m.fixture ORDER BY m.position",
            (concept_id,),
        )
    ).fetchall()
    chains = await (
        await conn.execute(
            "SELECT d.template_id, d.misconception_id, d.wrong_reasoning_chain_template, "
            "coalesce(t.parameter_slots, '[]') FROM distractor_templates d "
            "LEFT JOIN question_type_templates t ON t.template_id = d.question_type_id "
            "WHERE d.concept_id = %s AND d.faculty_approved ORDER BY d.position",
            (concept_id,),
        )
    ).fetchall()
    shown_options = "\n".join(
        f"  {o[0]}) {o[1]}   [{'correct' if o[2] else 'wrong'}]" for o in options
    )
    listed = (
        "\n".join(
            f"MISCONCEPTION {b[0]}: {b[1]} (symptom: {b[2]})\n"
            + "".join(
                f"  TEMPLATE {c[0]}: {c[2]} (slots: "
                + ", ".join(f"[PARAM_{s}]" for s in c[3])
                + ")\n"
                for c in chains
                if c[1] == b[0]
            )
            for b in beliefs
        )
        or "(none approved)"
    )
    slips = "\n".join(f"- {k}: {v}" for k, v in SLIPS.items())
    variables = {
        "question_id": question_id,
        "concept": f"{concept_id} ({q[3]})",
        "question": str(q[0]),
        "options": shown_options,
        "misconceptions": listed,
        "slips": slips,
        "threshold": str(THRESHOLD),
    }
    shown = (
        f"QUESTION {question_id} ({q[1]}): {q[0]}\n{shown_options}\n\nConcept {concept_id}: "
        f"{q[3]}\n\n{listed}"
    )
    source = {"kind": "text", "title": f"Options of {question_id}", "text": shown}
    return Context(variables, source, (f"question:{question_id}", f"concept:{concept_id}"))


# --- approval --------------------------------------------------------------------------------


async def apply_match(conn: Conn, item: Item) -> None:
    if item.state == "rejected" or item.final is None:
        return
    data = OptionMatch.model_validate(item.final).model_dump(mode="json")
    if data["question_id"] != item.entity_id:
        raise ReviewError(f"question_id: must stay {item.entity_id!r}")
    concept = await (
        await conn.execute(
            "SELECT primary_concept_id FROM questions WHERE question_id = %s", (item.entity_id,)
        )
    ).fetchone()
    if concept is None or concept[0] is None:
        raise ReviewError(f"{item.entity_id} has no primary concept")
    known = await known_for(conn, item.entity_id, str(concept[0]))
    broken = [v.text() for rule in rules_for(item.entity_id, known) for v in rule(data)]
    if broken:
        raise ReviewError("; ".join(broken))
    ids = dict(
        (str(r[0]), int(r[1]))
        for r in await (
            await conn.execute(
                "SELECT option_label, option_id FROM question_options WHERE question_id = %s",
                (item.entity_id,),
            )
        ).fetchall()
    )
    await conn.execute("DELETE FROM option_diagnoses WHERE question_id = %s", (item.entity_id,))
    for d in data["options"]:
        option_id = ids[d["label"]]
        mine = d["kind"] == "misconception"
        await conn.execute(
            "INSERT INTO option_diagnoses (option_id, question_id, kind, misconception_id, "
            "distractor_template_id, slip_pattern, confidence, what_you_calculated, "
            "what_happened, correct_step, params, item_id, approved_by) VALUES (%s, %s, %s, %s, "
            "%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                option_id,
                item.entity_id,
                d["kind"],
                d["misconception_id"] or None,
                d["distractor_template_id"] or None,
                d["slip_pattern"] or None,
                round(d["confidence"], 2),
                d["what_you_calculated"] or None,
                d["what_happened"] or None,
                d["correct_step"] or None,
                json.dumps({p["slot"]: p["value"] for p in d["params"]}) if mine else None,
                item.item_id,
                item.decided_by,
            ),
        )
        await conn.execute(
            "UPDATE question_options SET misconception_id = %s WHERE option_id = %s",
            (d["misconception_id"] or None, option_id),
        )


MATCH_KINDS = {KIND: ReviewKind(KIND, validate, apply_match)}


# --- runs ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class QuestionRun:
    question_id: str
    concept_id: str
    status: str  # staged | human | skipped | blocked
    reason: str
    item_id: UUID | None
    cost_usd: Decimal


class Matcher:
    """Matches every keyed MCQ under a scope whose concept has approved L6+7. Shared by the
    app, so its gate bounds every run to the tier's limit (the B23 bake-off lesson)."""

    def __init__(self, pool: Pool, gateway: Gateway, queue: ReviewQueue, scope: Any) -> None:
        self.pool, self.gateway, self.queue, self.scope = pool, gateway, queue, scope
        self.gate = asyncio.Semaphore(gateway.routes[TIER].max_concurrent)

    async def run(
        self, scope_id: str, cap: Decimal | None = None, regenerate: bool = False,
        fresh: bool = False,
    ) -> tuple[str, list[QuestionRun]]:  # fmt: skip
        subject, concepts = await self.scope(scope_id)
        async with self.pool.connection() as conn:
            rows = await (await conn.execute(QUESTIONS, (concepts,))).fetchall()
            ready = {
                str(r[0])
                for r in await (
                    await conn.execute(
                        "SELECT scope_id FROM layer_status WHERE scope_type = 'node' "
                        "AND layer = 'L6' AND state = 'approved' AND scope_id = ANY(%s)",
                        (concepts,),
                    )
                ).fetchall()
            }
            done = set() if regenerate else {
                str(r[0])
                for r in await (
                    await conn.execute(
                        "SELECT DISTINCT question_id FROM option_diagnoses "
                        "WHERE question_id = ANY(%s)",
                        ([str(r[0]) for r in rows],),
                    )
                ).fetchall()
            }  # fmt: skip
        if not rows:
            raise LayerError(422, "no_questions", f"no keyed MCQ is mapped under {scope_id!r}")
        stamp = f"{datetime.datetime.now(datetime.UTC):%Y%m%dT%H%M%S}"
        run_id = f"match:{scope_id}:{stamp}"

        async def one(question_id: str, concept_id: str) -> QuestionRun:
            if question_id in done:
                return QuestionRun(question_id, concept_id, "skipped", "approved", None, Decimal(0))
            if concept_id not in ready:
                return QuestionRun(question_id, concept_id, "blocked", "L6 is not approved",
                                   None, Decimal(0))  # fmt: skip
            async with self.pool.connection() as conn:
                known = await known_for(conn, question_id, concept_id)
                context = await context_for(conn, question_id, concept_id)

            async def read(_: Target) -> Context:
                return context

            contract = Contract(
                name=KIND, task=KIND, version="v1", tier=TIER, schema=OptionMatch,
                entity_type=ENTITY, review_kind=KIND, context=read,
                rules=rules_for(question_id, known), timeout_seconds=150.0, fresh=fresh,
                description=f"options of {question_id} matched to misconceptions",
            )  # fmt: skip
            loop = BuildLoop(self.gateway, self.gateway.ledger, self.queue)
            async with self.gate:
                outcome = await loop.run(
                    contract, Target(question_id, subject, concept_id), run_id, cap
                )
            reason = "pending review" if outcome.status == "skipped" else ""
            if outcome.status == "human":
                reason = "; ".join(v.text() for v in outcome.attempts[-1].violations)[:500]
            return QuestionRun(question_id, concept_id, outcome.status, reason,
                               outcome.item_id, outcome.cost_usd)  # fmt: skip

        try:  # one question's outage or budget stop cancels the others; raise it, not the group
            async with asyncio.TaskGroup() as group:
                tasks = [group.create_task(one(str(r[0]), str(r[1]))) for r in rows]
        except BaseExceptionGroup as failed:
            first: BaseException = failed
            while isinstance(first, BaseExceptionGroup):
                first = first.exceptions[0]
            raise first from failed
        return run_id, [t.result() for t in tasks]

    async def revise(self, question_id: str, by: str) -> QuestionRun:
        """Stage the question's approved match again, as it is and with no model call, so
        faculty can correct its text (as L5 `revise`, v0.50). Approval replaces the match;
        published cards stay as they are, so students get it with the next release."""
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute(
                    "SELECT q.subject, q.primary_concept_id, r.final FROM questions q "
                    "LEFT JOIN option_diagnoses d USING (question_id) "
                    "LEFT JOIN review_items r USING (item_id) WHERE q.question_id = %s "
                    "AND NOT q.fixture LIMIT 1",
                    (question_id,),
                )
            ).fetchone()
            if row is None:
                raise LayerError(404, "not_found", f"no question {question_id}")
            if row[2] is None:
                raise LayerError(409, "not_approved", f"{question_id} has no approved match")
            subject, concept_id, approved = str(row[0]), str(row[1]), row[2]
            context = await context_for(conn, question_id, concept_id)
        if await self.queue.pending(KIND, ENTITY, question_id):
            raise LayerError(409, "pending", f"{question_id} already has a match to review")
        note = flag("revise", f"the approved match, staged unchanged by {by} to correct")
        item_id = await self.queue.submit(
            Draft(KIND, subject, ENTITY, question_id, approved, by, concept_id=concept_id,
                  source_ref=context.source_ref, flags=(note,))
        )  # fmt: skip
        return QuestionRun(question_id, concept_id, "staged", "", item_id, Decimal(0))
