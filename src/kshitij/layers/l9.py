"""L9 core, question templates (baseline §15.5 B22; doc 13), reconciled to one contract (C6).

Decided with the owner on 9 Dec 2026 (baseline v0.37):

- **3 to 5 templates per concept, built from the approved L2 shapes** and the concept's
  past questions, each a literal instruction a question generator can run: every value
  that changes is a `[PARAM_X]` slot (the July 2026 audit's #1 defect: 94 of 155 templates
  were prose), and `parameter_slots` lists exactly those names.
- **MCQ or numeric** must cover the types the concept's past questions use (counted in SQL).
- **`required_components`** are snake_case trigger tokens. Before the subject's vocabulary is
  locked they are free; after it, approval refuses a token outside the lock (doc 10 Step 0).
- **Not built here:** paper composition rules (faculty policy), `wrong_option_sources` (needs
  L6+7, filled in B25) and composite templates (outside the MVP).
"""

import re
from typing import Any, Literal

from pydantic import Field

from kshitij.build.contract import Violation
from kshitij.kernel.models import StrictModel
from kshitij.layers.l2 import Difficulty
from kshitij.layers.l3 import Bloom

LAYER = "L9"
KIND = "layer_l9"
ENTITY = "question_type_templates"
PARAM = re.compile(r"\[PARAM_([A-Z][A-Z0-9_]{0,39})\]")
# A placeholder written any other way: [N], {VALUE}, <VALUE>, PARAM_X without brackets.
# Lower-case braces are left alone: LaTeX such as \frac{a}{b} is not a placeholder.
OTHER_PLACEHOLDER = re.compile(
    r"\[(?!PARAM_)[A-Z][A-Z0-9_]*\]|\{[A-Z_][A-Z0-9_]+\}|<[A-Z_]{2,}>"
    r"|(?<!\[)\bPARAM_[A-Z0-9_]+"
)
SLOT = re.compile(r"^[A-Z][A-Z0-9_]{0,39}$")
TOKEN = re.compile(r"^[a-z][a-z0-9_]{1,39}$")


class Calibration(StrictModel):
    easier: str = Field(min_length=10, max_length=300)
    harder: str = Field(min_length=10, max_length=300)


class Template(StrictModel):
    name: str = Field(min_length=3, max_length=80)
    question_type: Literal["MCQ", "numeric"]
    difficulty: Difficulty
    prompt_structure: str = Field(min_length=20, max_length=800)
    parameter_slots: list[str] = Field(min_length=1, max_length=8)
    difficulty_calibration: Calibration
    required_components: list[str] = Field(min_length=1, max_length=6)
    bloom: Bloom


class Templates(StrictModel):
    concept_id: str = Field(min_length=1, max_length=120)
    templates: list[Template] = Field(min_length=3, max_length=5)


def template_id(concept_id: str, position: int) -> str:
    return f"L9.{concept_id}.{position + 1:02d}"


def _v(rule: str, field: str, message: str) -> list[Violation]:
    return [Violation(rule, field, message)]


def concept_named(concept_id: str) -> Any:
    def rule(data: dict[str, Any]) -> list[Violation]:
        if data["concept_id"] == concept_id:
            return []
        return _v("concept_named", "concept_id", f"must be {concept_id!r}")

    return rule


def param_notation(data: dict[str, Any]) -> list[Violation]:
    """Every changing value is a [PARAM_X] slot; no other placeholder style."""
    found: list[Violation] = []
    for i, t in enumerate(data["templates"]):
        text = t["prompt_structure"]
        if not PARAM.search(text):
            found += _v(
                "param_notation",
                f"templates[{i}].prompt_structure",
                "write every changing value as a [PARAM_X] slot",
            )
        other = OTHER_PLACEHOLDER.findall(text)
        if other:
            found += _v(
                "param_notation",
                f"templates[{i}].prompt_structure",
                f"use [PARAM_X], not {', '.join(sorted(set(other)))}",
            )
    return found


def slots_match(data: dict[str, Any]) -> list[Violation]:
    """parameter_slots are exactly the names inside the prompt structure, each once."""
    found: list[Violation] = []
    for i, t in enumerate(data["templates"]):
        slots, used = t["parameter_slots"], set(PARAM.findall(t["prompt_structure"]))
        field = f"templates[{i}].parameter_slots"
        found += [
            Violation("slot_name", field, f"{s!r} is not UPPER_SNAKE")
            for s in slots
            if not SLOT.match(s)
        ]
        if len(set(slots)) != len(slots):
            found += _v("slots_match", field, "a slot is listed twice")
        missing, unused = sorted(used - set(slots)), sorted(set(slots) - used)
        if missing:
            found += _v("slots_match", field, f"used but not listed: {', '.join(missing)}")
        if unused:
            found += _v("slots_match", field, f"listed but not used: {', '.join(unused)}")
    return found


def tokens(data: dict[str, Any]) -> list[Violation]:
    found: list[Violation] = []
    for i, t in enumerate(data["templates"]):
        field = f"templates[{i}].required_components"
        found += [
            Violation("token_name", field, f"{c!r} is not snake_case")
            for c in t["required_components"]
            if not TOKEN.match(c)
        ]
        if len(set(t["required_components"])) != len(t["required_components"]):
            found += _v("token_name", field, "a token is listed twice")
    return found


def distinct(data: dict[str, Any]) -> list[Violation]:
    found: list[Violation] = []
    for key in ("name", "prompt_structure"):
        seen = [" ".join(t[key].lower().split()) for t in data["templates"]]
        if len(set(seen)) != len(seen):
            found += _v("distinct", "templates", f"two templates have the same {key}")
    return found


def covers_types(counted: dict[str, Any]) -> Any:
    """The templates cover each question type the concept's past questions use (SQL)."""

    def rule(data: dict[str, Any]) -> list[Violation]:
        have = {t["question_type"] for t in data["templates"]}
        need = {"MCQ"} if counted["mcq"] else set()
        need |= {"numeric"} if counted["numeric"] else set()
        return [
            Violation(
                "covers_types",
                "templates",
                f"no {t} template, but the concept's past questions include one",
            )
            for t in sorted(need - have)
        ]

    return rule


def in_vocabulary(locked: set[str], version: int) -> Any:
    """After the lock: every token is one of the locked version's (doc 10 Step 0)."""

    def rule(data: dict[str, Any]) -> list[Violation]:
        return [
            Violation(
                "in_vocabulary",
                f"templates[{i}].required_components",
                f"{c!r} is not in locked vocabulary v{version}; use a locked token, "
                "or propose an addition",
            )
            for i, t in enumerate(data["templates"])
            for c in t["required_components"]
            if c not in locked
        ]

    return rule


RULES = (param_notation, slots_match, tokens, distinct)


def rules_for(concept_id: str, counted: dict[str, Any] | None = None) -> tuple[Any, ...]:
    """The model's output and a faculty edit. The type coverage needs the SQL counts, so an
    edit checked without them is checked again on approval."""
    extra = (covers_types(counted),) if counted is not None else ()
    return (concept_named(concept_id), *RULES, *extra)
