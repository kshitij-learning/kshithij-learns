"""The B29 fixture: about 10 questions for one topic, with options, cards and probes, loaded
into the same tables real content uses (B29 decision 1, amended) and marked `fixture`.

    python -m kshitij.content.fixture check     validate every card, no database
    python -m kshitij.content.fixture sheet     the review sheet, as Markdown
    python -m kshitij.content.fixture load      dev and staging only; idempotent
    python -m kshitij.content.fixture unload    dev and staging only; also removes answers
                                                and gap rows that point at fixture content

Every card is built and validated against the contract (kshitij.content.cards) before
anything is written, and the whole load is one transaction. Fixture rows keep
faculty_approved false: they are visible because they are fixture, and each card's
provenance names who checked it.
"""

import argparse
import json
import os
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from importlib import resources
from typing import Any, Literal

import psycopg
from pydantic import Field

from kshitij.content.cards import (
    ConceptFallbackCard,
    ConceptId,
    ExecutionSlipCard,
    MisconceptionCard,
    Text,
    parse_card,
)
from kshitij.kernel.models import StrictModel

ALLOWED_ENVIRONMENTS = ("dev", "staging")
Conn = psycopg.Connection[tuple[Any, ...]]
AnyCard = MisconceptionCard | ExecutionSlipCard | ConceptFallbackCard

# --- the fixture file -------------------------------------------------------------------


class VersionSpec(StrictModel):
    version_id: str = Field(pattern=r"^fixture-[a-z0-9._-]{2,72}$")
    label: str
    checked_by: str = Field(min_length=1)
    checked_on: str | None


class ConceptSpec(StrictModel):
    concept_id: ConceptId
    name: Text
    level: int = Field(ge=1, le=5)
    parent_id: ConceptId | None


class PrereqSpec(StrictModel):
    concept_id: ConceptId
    why: Text


class MisconceptionSpec(StrictModel):
    misconception_id: ConceptId
    severity: Literal["Critical", "Very High", "High", "Medium", "Low"]
    statement: Text
    correct_conception: Text
    why_held: Text
    remediation: Text
    student_friendly_explanation: Text
    prereq: list[PrereqSpec] = Field(max_length=2)


class ProbeOptionSpec(StrictModel):
    label: str = Field(pattern=r"^[A-D]$")
    text: Text


class ProbeSpec(StrictModel):
    key: str
    misconception_id: ConceptId
    prompt: Text
    options: list[ProbeOptionSpec]
    correct_label: str
    practice_probe: Text


class SlipSpec(StrictModel):
    pattern_id: str
    name: Text


class MisconceptionDiagnosis(StrictModel):
    type: Literal["misconception"]
    misconception_id: ConceptId
    what_you_calculated: Text


class SlipDiagnosis(StrictModel):
    type: Literal["execution_slip"]
    pattern_id: str
    what_happened: Text
    correct_step: Text


class Unmapped(StrictModel):
    type: Literal["unmapped"]


class OptionSpec(StrictModel):
    label: str = Field(pattern=r"^[A-D]$")
    text: Text
    correct: bool
    diagnosis: MisconceptionDiagnosis | SlipDiagnosis | Unmapped | None = None


class QuestionSpec(StrictModel):
    question_id: str = Field(pattern=r"^FIX_Q[0-9]{2}$")
    type: Literal["MCQ", "numeric"]
    text: Text
    correct_answer: str
    concept_id: ConceptId
    solution_path: list[Text]
    related_misconceptions: list[ConceptId] = Field(max_length=3)
    fallback_probe: str
    options: list[OptionSpec] = Field(default_factory=list)


class FixtureSpec(StrictModel):
    version: VersionSpec
    concepts: list[ConceptSpec]
    misconceptions: list[MisconceptionSpec]
    probes: list[ProbeSpec]
    slip_patterns: list[SlipSpec]
    questions: list[QuestionSpec]


def read_spec(name: str = "functions_domain.json") -> FixtureSpec:
    text = resources.files("kshitij.content.fixtures").joinpath(name).read_text()
    return FixtureSpec.model_validate_json(text)


# --- building the cards -----------------------------------------------------------------


@dataclass(frozen=True)
class BuiltCard:
    question_id: str
    option_label: str | None  # None: the card for a numeric question
    card: AnyCard


def build_cards(spec: FixtureSpec, probe_ids: dict[str, int]) -> list[BuiltCard]:
    """Every card the fixture serves, validated against the contract. `probe_ids` maps each
    probe's key to its database id (any positive ids, for a check without a database)."""
    concepts = {c.concept_id: c for c in spec.concepts}
    misconceptions = {m.misconception_id: m for m in spec.misconceptions}
    probes = {p.key: p for p in spec.probes}
    probe_of = {p.misconception_id: p.key for p in spec.probes}
    slips = {s.pattern_id: s for s in spec.slip_patterns}
    checked = spec.version.checked_by

    def probe(key: str) -> dict[str, Any]:
        p = probes[key]
        return {
            "probe_id": probe_ids[key],
            "misconception_id": p.misconception_id,
            "prompt": p.prompt,
            "options": [o.model_dump() for o in p.options],
            "correct_label": p.correct_label,
        }

    def hints(ids: list[str]) -> list[dict[str, str]]:
        seen: dict[str, dict[str, str]] = {}
        for mid in ids:
            for h in misconceptions[mid].prereq:
                seen.setdefault(
                    h.concept_id,
                    {"concept_id": h.concept_id, "name": concepts[h.concept_id].name, "why": h.why},
                )
        return list(seen.values())[:2]

    def provenance(misconception_id: str | None) -> dict[str, Any]:
        return {
            "content_version": spec.version.version_id,
            "fixture": True,
            "misconception_id": misconception_id,
            "distractor_template_id": None,
            "approved_by": f"fixture, {checked}",
            "approved_at": spec.version.checked_on,
        }

    def fallback(q: QuestionSpec, reason: str) -> dict[str, Any]:
        return {
            "card_type": "concept_fallback",
            "reason": reason,
            "solution_path": q.solution_path,
            "top_misconceptions": [
                {"misconception_id": m, "statement": misconceptions[m].statement}
                for m in q.related_misconceptions
            ],
            "prereq_hints": hints(q.related_misconceptions),
            "probe": probe(q.fallback_probe),
            "provenance": provenance(None),
        }

    built: list[BuiltCard] = []
    for q in spec.questions:
        common = {"concept_id": q.concept_id, "concept_name": concepts[q.concept_id].name}
        if q.type == "numeric":
            card = parse_card({**common, **fallback(q, "numeric")})
            built.append(BuiltCard(q.question_id, None, card))
            continue
        for option in q.options:
            d = option.diagnosis
            if option.correct:
                continue
            if isinstance(d, MisconceptionDiagnosis):
                m = misconceptions[d.misconception_id]
                data: dict[str, Any] = {
                    "card_type": "misconception",
                    "misconception_id": m.misconception_id,
                    "what_you_calculated": d.what_you_calculated,
                    "why_it_felt_right": m.why_held,
                    "root_belief": m.student_friendly_explanation,
                    "how_to_fix": m.remediation,
                    "prereq_hints": hints([m.misconception_id]),
                    "probe": probe(probe_of[m.misconception_id]),
                    "provenance": provenance(m.misconception_id),
                }
            elif isinstance(d, SlipDiagnosis):
                s = slips[d.pattern_id]
                data = {
                    "card_type": "execution_slip",
                    "slip_pattern": {"pattern_id": s.pattern_id, "name": s.name},
                    "what_happened": d.what_happened,
                    "correct_step": d.correct_step,
                    "provenance": provenance(None),
                }
            else:  # unmapped: a wrong answer still gets a card, never nothing (C4)
                data = fallback(q, "unmapped_option")
            built.append(BuiltCard(q.question_id, option.label, parse_card({**common, **data})))
    return built


def spread(kind: str, keys: list[str]) -> None:
    """Answer keys must not all be one letter, or "always pick A" scores full marks (v1 did:
    every multiple-choice key was A and every probe key B; fixed in v2, 2 Dec 2026)."""
    if len(keys) > 1 and len(set(keys)) == 1:
        raise ValueError(f"every {kind} answer key is {keys[0]}: spread the keys across A-D")


def check(spec: FixtureSpec) -> list[BuiltCard]:
    """Validate the whole fixture without a database; raises on the first problem."""
    for q in spec.questions:
        labels = [o.label for o in q.options]
        if q.type == "MCQ":
            correct = [o.label for o in q.options if o.correct]
            if labels != ["A", "B", "C", "D"] or correct != [q.correct_answer]:
                raise ValueError(f"{q.question_id}: needs options A-D with one correct key")
            if any((o.diagnosis is None) != o.correct for o in q.options):
                raise ValueError(f"{q.question_id}: every wrong option needs a diagnosis")
        elif q.options:
            raise ValueError(f"{q.question_id}: a numeric question has no options")
    spread("question", [q.correct_answer for q in spec.questions if q.type == "MCQ"])
    spread("probe", [p.correct_label for p in spec.probes])
    cards = build_cards(spec, {p.key: n for n, p in enumerate(spec.probes, start=1)})
    wrong = sum(len(q.options) - 1 if q.options else 1 for q in spec.questions)
    if len(cards) != wrong:
        raise ValueError(f"{len(cards)} cards for {wrong} wrong answers")
    return cards


# --- the database -----------------------------------------------------------------------


def loaded(conn: Conn, version_id: str) -> bool:
    row = conn.execute(
        "SELECT state FROM content_versions WHERE version_id = %s", (version_id,)
    ).fetchone()
    return row is not None and row[0] == "published"


def load(conn: Conn, spec: FixtureSpec, by: str) -> int:
    """Write the fixture and publish its version, in one transaction; returns the number of
    cards, or 0 when it was already loaded."""
    check(spec)
    v = spec.version
    with conn.transaction():
        if loaded(conn, v.version_id):
            return 0
        conn.execute(
            "INSERT INTO content_versions (version_id, label, fixture, created_by) "
            "VALUES (%s, %s, true, %s)",
            (v.version_id, v.label, by),
        )
        for c in spec.concepts:  # parents come first in the file
            conn.execute(
                "INSERT INTO concept_nodes (concept_id, subject, level, parent_id, name, fixture) "
                "VALUES (%s, 'Mathematics', %s, %s, %s, true)",
                (c.concept_id, c.level, c.parent_id, c.name),
            )
        for m in spec.misconceptions:
            conn.execute(
                "INSERT INTO misconceptions (misconception_id, statement, correct_conception, "
                "why_held, remediation, student_friendly_explanation, severity, fixture) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, true)",
                (
                    m.misconception_id,
                    m.statement,
                    m.correct_conception,
                    m.why_held,
                    m.remediation,
                    m.student_friendly_explanation,
                    m.severity,
                ),
            )
        concept_of = {
            d.misconception_id: q.concept_id
            for q in spec.questions
            for o in q.options
            if isinstance(d := o.diagnosis, MisconceptionDiagnosis)
        }
        for mid, concept_id in concept_of.items():
            conn.execute(
                "INSERT INTO misconception_concept_links (misconception_id, concept_id) "
                "VALUES (%s, %s)",
                (mid, concept_id),
            )
        probe_ids: dict[str, int] = {}
        for p in spec.probes:
            row = conn.execute(
                "INSERT INTO diagnostic_probes (misconception_id, diagnostic_probe, "
                "practice_probe, options, correct_label, content_version, fixture) "
                "VALUES (%s, %s, %s, %s, %s, %s, true) RETURNING probe_id",
                (
                    p.misconception_id,
                    p.prompt,
                    p.practice_probe,
                    json.dumps([o.model_dump() for o in p.options]),
                    p.correct_label,
                    v.version_id,
                ),
            ).fetchone()
            assert row is not None  # noqa: S101 - INSERT ... RETURNING
            probe_ids[p.key] = int(row[0])
        option_ids = _questions(conn, spec)
        cards = build_cards(spec, probe_ids)
        for built in cards:
            card = built.card
            conn.execute(
                "INSERT INTO diagnostic_cards (content_version, question_id, option_id, "
                "card_type, concept_id, misconception_id, probe_id, card) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    v.version_id,
                    built.question_id,
                    option_ids.get((built.question_id, built.option_label or "")),
                    card.card_type,
                    card.concept_id,
                    card.misconception_id if isinstance(card, MisconceptionCard) else None,
                    _probe_id(card),
                    card.model_dump_json(),
                ),
            )
        conn.execute(
            "UPDATE content_versions SET state = 'published', published_by = %s, "
            "published_at = now() WHERE version_id = %s",
            (by, v.version_id),
        )
    return len(cards)


def _questions(conn: Conn, spec: FixtureSpec) -> dict[tuple[str, str], int]:
    option_ids: dict[tuple[str, str], int] = {}
    for order, q in enumerate(spec.questions, start=1):
        conn.execute(
            "INSERT INTO questions (question_id, exam_type, subject, question_text, "
            "question_type, correct_answer, order_in_paper, section, primary_concept_id, "
            "fixture) VALUES (%s, 'JEE Main', 'Mathematics', %s, %s, %s, %s, %s, %s, true)",
            (
                q.question_id,
                q.text,
                q.type,
                q.correct_answer,
                order,
                "Section A" if q.type == "MCQ" else "Section B",
                q.concept_id,
            ),
        )
        for o in q.options:
            mid = (
                o.diagnosis.misconception_id
                if isinstance(o.diagnosis, MisconceptionDiagnosis)
                else None
            )
            row = conn.execute(
                "INSERT INTO question_options (question_id, option_label, option_text, "
                "is_correct, misconception_id, fixture) VALUES (%s, %s, %s, %s, %s, true) "
                "RETURNING option_id",
                (q.question_id, o.label, o.text, o.correct, mid),
            ).fetchone()
            assert row is not None  # noqa: S101 - INSERT ... RETURNING
            option_ids[(q.question_id, o.label)] = int(row[0])
    return option_ids


def _probe_id(card: AnyCard) -> int | None:
    probe = getattr(card, "probe", None)
    return probe.probe_id if probe is not None else None


UNLOAD = (
    # Dev and staging answers and gap rows that point at fixture content go first: the
    # evidence and probe answers that refer to those answers before the answers themselves.
    "DELETE FROM gap_evidence WHERE answer_id IN (SELECT answer_id FROM student_answers "
    "WHERE question_id IN (SELECT question_id FROM questions WHERE fixture)) "
    "OR concept_id IN (SELECT concept_id FROM concept_nodes WHERE fixture)",
    "DELETE FROM probe_answers WHERE answer_id IN (SELECT answer_id FROM student_answers "
    "WHERE question_id IN (SELECT question_id FROM questions WHERE fixture))",
    "DELETE FROM student_answers WHERE question_id IN "
    "(SELECT question_id FROM questions WHERE fixture)",
    "DELETE FROM chapter_tests WHERE content_version IN "
    "(SELECT version_id FROM content_versions WHERE fixture)",
    "DELETE FROM student_gap_profiles WHERE concept_id IN "
    "(SELECT concept_id FROM concept_nodes WHERE fixture)",
    "DELETE FROM diagnostic_cards WHERE content_version IN "
    "(SELECT version_id FROM content_versions WHERE fixture)",
    "DELETE FROM diagnostic_probes WHERE fixture",
    "DELETE FROM question_options WHERE fixture",
    "DELETE FROM questions WHERE fixture",
    "DELETE FROM misconception_concept_links WHERE misconception_id LIKE 'FIX.%'",
    "DELETE FROM misconceptions WHERE fixture",
    "DELETE FROM content_versions WHERE fixture",
)


def unload(conn: Conn) -> dict[str, int]:
    removed: dict[str, int] = {}
    with conn.transaction():
        for statement in UNLOAD:
            table = statement.split()[2]
            removed[table] = removed.get(table, 0) + conn.execute(statement).rowcount
        # Concepts last, children before parents (parent_id refers to concept_nodes).
        while True:
            count = conn.execute(
                "DELETE FROM concept_nodes c WHERE fixture AND NOT EXISTS "
                "(SELECT 1 FROM concept_nodes child WHERE child.parent_id = c.concept_id)"
            ).rowcount
            removed["concept_nodes"] = removed.get("concept_nodes", 0) + count
            if count == 0:
                break
    return removed


# --- the review sheet -------------------------------------------------------------------


def sheet(spec: FixtureSpec) -> Iterator[str]:
    """The fixture as one readable document for the person who checks it (decision 5)."""
    cards = {(b.question_id, b.option_label): b.card for b in check(spec)}
    yield f"# {spec.version.label}"
    yield f"Version `{spec.version.version_id}` · checked by: {spec.version.checked_by}"
    yield "## Misconceptions"
    for m in spec.misconceptions:
        yield f"### {m.misconception_id} ({m.severity})"
        yield f"- **Wrong belief:** {m.statement}"
        yield f"- **Correct idea:** {m.correct_conception}"
        yield f"- **Why it is held:** {m.why_held}"
        yield f"- **To the student:** {m.student_friendly_explanation}"
        yield f"- **Fix:** {m.remediation}"
    yield "## Probes"
    for p in spec.probes:
        options = " · ".join(f"**{o.label}** {o.text}" for o in p.options)
        yield f"- **{p.key}** ({p.misconception_id}): {p.prompt} {options} → **{p.correct_label}**"
    yield "## Questions and cards"
    for q in spec.questions:
        yield f"### {q.question_id} ({q.type}, key {q.correct_answer})"
        yield q.text
        for o in q.options:
            yield f"- **{o.label}** {o.text}" + (" ✓" if o.correct else "")
        yield "Solution: " + " ".join(q.solution_path)
        for key, card in cards.items():
            if key[0] == q.question_id:
                yield (
                    f"- **Card for {key[1] or 'a wrong numeric answer'}** ({card.card_type}): "
                    + _summary(card)
                )


def _summary(card: AnyCard) -> str:
    if isinstance(card, MisconceptionCard):
        return f"{card.what_you_calculated} → {card.misconception_id}, probe {card.probe.probe_id}"
    if isinstance(card, ExecutionSlipCard):
        return f"{card.what_happened} Fix: {card.correct_step}"
    return f"{card.reason}; top misconceptions " + ", ".join(
        m.misconception_id for m in card.top_misconceptions
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["check", "sheet", "load", "unload"])
    parser.add_argument("--by", default="b29-fixture")
    args = parser.parse_args(argv)
    spec = read_spec()
    if args.command == "check":
        print(f"fixture {spec.version.version_id}: {len(check(spec))} cards valid")
        return 0
    if args.command == "sheet":
        print("\n\n".join(sheet(spec)))
        return 0
    environment = os.environ.get("DEPLOY_ENVIRONMENT", "")
    if environment not in ALLOWED_ENVIRONMENTS:
        print(
            "refused: fixture content is loaded only in dev and staging, not "
            + (environment or "an unnamed environment")
        )
        return 2
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        if args.command == "load":
            cards = load(conn, spec, args.by)
            print(
                f"fixture {spec.version.version_id}: "
                + (f"{cards} cards loaded and published" if cards else "already loaded")
            )
        else:
            print("fixture removed: " + json.dumps(unload(conn)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
