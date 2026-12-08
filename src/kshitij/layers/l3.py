"""L3, learning objectives (baseline §15.5 B21; doc 08), reconciled to one contract (C6).

1 to 3 objectives per concept, each with a technical statement (L1's vocabulary), a
plain-language statement shown to students (second person), a Bloom's level, a measurable
mastery criterion and a proposed weekly practice volume. The July 2026 audit found mastery
and weekly volume sparse, so both are required and mastery must carry a number. Faculty set
the final weekly volume and the students' wording when they approve (doc 08 §1).
"""

import re
from typing import Any, Literal

from pydantic import Field

from kshitij.build.contract import Violation
from kshitij.kernel.models import StrictModel

LAYER = "L3"
KIND = "layer_l3"
ENTITY = "learning_objectives"
Bloom = Literal["remember", "understand", "apply", "analyse", "evaluate", "create"]
NUMBER = re.compile(r"\d")
SECOND_PERSON = re.compile(r"\b(you|your)\b", re.IGNORECASE)
VAGUE = re.compile(r"\b(good|sound|solid|adequate|proper)\s+(understanding|grasp)\b", re.I)


class Objective(StrictModel):
    technical: str = Field(min_length=10, max_length=300)
    student_facing: str = Field(min_length=10, max_length=300)
    bloom: Bloom
    mastery: str = Field(min_length=5, max_length=200)
    weekly_volume: int = Field(ge=1, le=20)


class Objectives(StrictModel):
    concept_id: str = Field(min_length=1, max_length=120)
    objectives: list[Objective] = Field(min_length=1, max_length=3)


def _v(rule: str, field: str, message: str) -> list[Violation]:
    return [Violation(rule, field, message)]


def concept_named(concept_id: str) -> Any:
    def rule(data: dict[str, Any]) -> list[Violation]:
        if data["concept_id"] == concept_id:
            return []
        return _v("concept_named", "concept_id", f"must be {concept_id!r}")

    return rule


def mastery_has_number(data: dict[str, Any]) -> list[Violation]:
    found: list[Violation] = []
    for i, o in enumerate(data["objectives"]):
        if not NUMBER.search(o["mastery"]) or VAGUE.search(o["mastery"]):
            found += _v(
                "mastery_has_number",
                f"objectives[{i}].mastery",
                "give a measurable threshold, such as a % or a number of attempts",
            )
    return found


def student_voice(data: dict[str, Any]) -> list[Violation]:
    found: list[Violation] = []
    for i, o in enumerate(data["objectives"]):
        if not SECOND_PERSON.search(o["student_facing"]):
            found += _v(
                "student_voice",
                f"objectives[{i}].student_facing",
                "speak to the student in the second person ('you')",
            )
        if " ".join(o["technical"].lower().split()) == " ".join(
            o["student_facing"].lower().split()
        ):
            found += _v(
                "student_voice",
                f"objectives[{i}].student_facing",
                "must be a plain-language rewrite, not the technical statement",
            )
    return found


def distinct(data: dict[str, Any]) -> list[Violation]:
    seen = [" ".join(o["technical"].lower().split()) for o in data["objectives"]]
    if len(set(seen)) == len(seen):
        return []
    return _v("distinct", "objectives", "two objectives say the same thing")


RULES = (mastery_has_number, student_voice, distinct)


def rules_for(concept_id: str) -> tuple[Any, ...]:
    return (concept_named(concept_id), *RULES)
