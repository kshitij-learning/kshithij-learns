"""L2, the exam overlay (baseline §15.5 B21; doc 07), reconciled to one contract (C6).

Decided with the owner on 8 Dec 2026 (baseline v0.36):

- **Counts are SQL's, never the model's (S1).** Sessions appeared out of sessions ingested
  (no hard-coded 13), questions, sections and marks are counted in SQL and shown to the model
  as facts; the model's output carries no count, and a rule refuses one. Weightage
  (HIGH/MEDIUM/LOW) is computed from those counts when faculty approve, not by the model.
- **The model writes question templates** (shapes, never full questions, each with named
  parameter slots) and a typical difficulty with a reason: NTA publishes no per-question
  difficulty, so it is labelled the model's judgement and faculty may edit it.
- **A concept with no mapped question gets no model call**: a counts-only overlay (LOW, no
  templates) is staged with `no_evidence`, rather than templates invented from nothing.
- **Paper composition rules are not built**: they are faculty policy for mock exams (doc 07),
  outside the MVP.
"""

import re
from typing import Any, Literal

from pydantic import Field

from kshitij.build.contract import Violation
from kshitij.kernel.models import StrictModel

LAYER = "L2"
KIND = "layer_l2"
ENTITY = "exam_overlay"
EXAM_TYPE = "jee_mains"
HIGH_SHARE = 0.6  # appeared in at least this share of the ingested sessions -> HIGH
Difficulty = Literal["Easy", "Easy-Medium", "Medium", "Medium-Hard", "Hard"]
DIFFICULTY_RANGE = {  # on a 1-5 scale, stored as exam_overlays.difficulty_range
    "Easy": (1, 2),
    "Easy-Medium": (1, 3),
    "Medium": (2, 4),
    "Medium-Hard": (3, 5),
    "Hard": (4, 5),
}
SLOT = re.compile(r"^[A-Z][A-Z0-9_]{0,39}$")
# A count in prose: "3/5", "3 of 5", "in 4 papers", "60%". Words such as "once" are left
# alone: "applied once" describes a method, not how often a concept is tested.
COUNT = re.compile(
    r"\d+\s*(/|out of|of)\s*\d+|\d+\s*(papers?|sessions?|shifts?|times|questions?|years?)\b"
    r"|\d+(\.\d+)?\s*%",
    re.IGNORECASE,
)
OPTION = re.compile(r"\(\s*[A-D1-4]\s*\)|\bOptions?\s*:", re.IGNORECASE)


class Template(StrictModel):
    name: str = Field(min_length=3, max_length=80)
    shape: str = Field(min_length=10, max_length=240)
    param_slots: list[str] = Field(min_length=1, max_length=6)


class Overlay(StrictModel):
    concept_id: str = Field(min_length=1, max_length=120)
    templates: list[Template] = Field(default=[], max_length=5)
    difficulty: Difficulty | None = None
    difficulty_reason: str = Field(default="", max_length=300)


def weightage(appeared: int, total: int) -> str:
    """HIGH, MEDIUM or LOW from the sessions counted in SQL (decision 2)."""
    if total and appeared / total >= HIGH_SHARE:
        return "high"
    return "medium" if appeared else "low"


def _v(rule: str, field: str, message: str) -> list[Violation]:
    return [Violation(rule, field, message)]


def concept_named(concept_id: str) -> Any:
    def rule(data: dict[str, Any]) -> list[Violation]:
        if data["concept_id"] == concept_id:
            return []
        return _v("concept_named", "concept_id", f"must be {concept_id!r}")

    return rule


def has_templates(data: dict[str, Any]) -> list[Violation]:
    """A concept the model is asked about has questions, so it has at least one shape and a
    difficulty with a reason."""
    found: list[Violation] = []
    if not data["templates"]:
        found += _v("has_templates", "templates", "give 1 to 5 question shapes")
    if data["difficulty"] is None or not data["difficulty_reason"].strip():
        found += _v("has_templates", "difficulty", "give a difficulty and its reason")
    return found


def shapes_not_questions(data: dict[str, Any]) -> list[Violation]:
    """A template is a shape, not a question: no options, not a question sentence."""
    found: list[Violation] = []
    for i, t in enumerate(data["templates"]):
        shape = t["shape"].strip()
        if shape.endswith("?") or OPTION.search(shape):
            found += _v(
                "shape_not_question",
                f"templates[{i}].shape",
                "describe the shape of the question, not a question itself",
            )
    return found


def distinct(data: dict[str, Any]) -> list[Violation]:
    found: list[Violation] = []
    names = [" ".join(t["name"].lower().split()) for t in data["templates"]]
    if len(set(names)) != len(names):
        found += _v("distinct", "templates", "two templates have the same name")
    for i, t in enumerate(data["templates"]):
        slots = t["param_slots"]
        if len(set(slots)) != len(slots):
            found += _v("distinct", f"templates[{i}].param_slots", "a slot is named twice")
        found += [
            Violation("slot_name", f"templates[{i}].param_slots", f"{s!r} is not UPPER_SNAKE")
            for s in slots
            if not SLOT.match(s)
        ]
    return found


def no_counts(data: dict[str, Any]) -> list[Violation]:
    """S1: how often a concept is tested is counted in SQL; the model states no count."""
    texts = [("difficulty_reason", data["difficulty_reason"])]
    for i, t in enumerate(data["templates"]):
        texts += [(f"templates[{i}].name", t["name"]), (f"templates[{i}].shape", t["shape"])]
    return [
        Violation("no_counts", field, "states a count; counts come from SQL (S1)")
        for field, text in texts
        if COUNT.search(text)
    ]


RULES = (shapes_not_questions, distinct, no_counts)


def rules_for(concept_id: str) -> tuple[Any, ...]:
    """The model's output: every rule, and it must have templates (it is only asked about a
    concept with questions)."""
    return (concept_named(concept_id), has_templates, *RULES)


def edit_rules_for(concept_id: str) -> tuple[Any, ...]:
    """A faculty edit: the same rules; whether templates are required depends on the SQL
    counts, which approval checks."""
    return (concept_named(concept_id), *RULES)
