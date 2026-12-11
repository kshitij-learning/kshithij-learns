"""L6+7 distractor templates (baseline §15.5 B24; doc 11), reconciled to one contract (C6).

Decided with the owner on 11 Dec 2026 (baseline v0.40):

- **One call per concept** on the fill tier (Gemini 3.5 Flash-Lite, doc 11 §2), for every
  eligible pair at once. A pair is one of the concept's approved misconceptions and one of its
  approved L9 templates whose `required_components` share a token with the misconception's
  `trigger_features` (doc 11's trigger filter, computed in SQL, not by the model).
- **The wrong reasoning chain is the actual calculation** with numbers and an `=` (doc 11 §6),
  and its `[PARAM_X]` slots must be the paired template's slots: a mismatch breaks
  instantiation silently. Every slot it uses has a default (`param_defaults`, empty on 100%
  of records in the July 2026 audit), sent as a list because Gemini's schema subset has no
  free-form object.
- **`fix_cue`** (the prompt's name; doc 02 called it `surgical_deflection`) gets its own
  column. Display priority starts HIGH for Critical and High misconceptions; faculty may
  change it.
"""

import re
from typing import Any, Literal

from pydantic import Field

from kshitij.build.contract import Violation
from kshitij.content.cards import balanced_latex
from kshitij.kernel.models import StrictModel
from kshitij.layers.l9 import OTHER_PLACEHOLDER, PARAM, SLOT

LAYER = "L6"
KIND = "layer_l6"
ENTITY = "distractor_templates"
MAX_PER_CONCEPT = 40
DIGIT = re.compile(r"\d")

Pair = tuple[str, str]  # (misconception_id, L9 template_id)


class Default(StrictModel):
    slot: str = Field(min_length=1, max_length=40, description="a slot name, without PARAM_")
    value: str = Field(min_length=1, max_length=60)


class Distractor(StrictModel):
    misconception_id: str = Field(min_length=1, max_length=120)
    question_type_id: str = Field(min_length=1, max_length=140, description="the L9 template")
    trigger_condition: list[str] = Field(min_length=1, max_length=6)
    wrong_reasoning_chain: str = Field(min_length=30, max_length=1200)
    how_it_catches: str = Field(min_length=10, max_length=400)
    fix_cue: str = Field(min_length=10, max_length=300)
    param_defaults: list[Default] = Field(max_length=8)
    report_display_priority: Literal["HIGH", "LOW"]


class Distractors(StrictModel):
    concept_id: str = Field(min_length=1, max_length=120)
    distractors: list[Distractor] = Field(max_length=MAX_PER_CONCEPT)


def template_id(concept_id: str, position: int) -> str:
    return f"DT.{concept_id}.{position + 1:02d}"


def _v(rule: str, field: str, message: str) -> list[Violation]:
    return [Violation(rule, field, message)]


def concept_named(concept_id: str) -> Any:
    def rule(data: dict[str, Any]) -> list[Violation]:
        if data["concept_id"] == concept_id:
            return []
        return _v("concept_named", "concept_id", f"must be {concept_id!r}")

    return rule


def pairs(eligible: dict[Pair, set[str]]) -> Any:
    """Each distractor is one eligible pair, and each eligible pair has exactly one."""

    def rule(data: dict[str, Any]) -> list[Violation]:
        found: list[Violation] = []
        seen: set[Pair] = set()
        for i, d in enumerate(data["distractors"]):
            pair = (d["misconception_id"], d["question_type_id"])
            if pair not in eligible:
                found += _v(
                    "pair_eligible",
                    f"distractors[{i}]",
                    f"{pair[0]} x {pair[1]} is not an eligible pair (no shared trigger token)",
                )
            elif pair in seen:
                found += _v("pair_once", f"distractors[{i}]", f"{pair[0]} x {pair[1]} twice")
            seen.add(pair)
        missing = sorted(set(eligible) - seen)
        if missing:
            found += _v(
                "pairs_covered",
                "distractors",
                "no template for: " + ", ".join(f"{m} x {t}" for m, t in missing),
            )
        return found

    return rule


def triggers(eligible: dict[Pair, set[str]]) -> Any:
    """The trigger condition is tokens the pair actually shares."""

    def rule(data: dict[str, Any]) -> list[Violation]:
        found: list[Violation] = []
        for i, d in enumerate(data["distractors"]):
            shared = eligible.get((d["misconception_id"], d["question_type_id"]))
            if shared is None:
                continue  # reported by pairs
            extra = sorted(set(d["trigger_condition"]) - shared)
            if extra:
                found += _v(
                    "trigger_shared",
                    f"distractors[{i}].trigger_condition",
                    f"{', '.join(extra)} not shared by the misconception and the template "
                    f"(shared: {', '.join(sorted(shared))})",
                )
        return found

    return rule


def slots(known: dict[str, list[str]]) -> Any:
    """[PARAM_X] slots exist in the paired L9 template, no other placeholder style is used,
    and every slot used has exactly one default (doc 11 §6, §7)."""

    def rule(data: dict[str, Any]) -> list[Violation]:
        found: list[Violation] = []
        for i, d in enumerate(data["distractors"]):
            chain, field = d["wrong_reasoning_chain"], f"distractors[{i}]"
            used = set(PARAM.findall(chain))
            allowed = known.get(d["question_type_id"])
            if allowed is not None:
                unknown = sorted(used - set(allowed))
                if unknown:
                    found += _v(
                        "slot_match",
                        f"{field}.wrong_reasoning_chain",
                        f"{', '.join(unknown)} not in {d['question_type_id']}'s slots "
                        f"({', '.join(allowed)})",
                    )
            other = OTHER_PLACEHOLDER.findall(chain)
            if other:
                found += _v(
                    "param_notation",
                    f"{field}.wrong_reasoning_chain",
                    f"use [PARAM_X], not {', '.join(sorted(set(other)))}",
                )
            named = [p["slot"] for p in d["param_defaults"]]
            bad = [s for s in named if not SLOT.match(s)]
            if bad:
                found += _v("slot_name", f"{field}.param_defaults", f"{bad} not UPPER_SNAKE")
            if len(set(named)) != len(named):
                found += _v("defaults_complete", f"{field}.param_defaults", "a slot twice")
            missing, extra = sorted(used - set(named)), sorted(set(named) - used)
            if missing:
                found += _v(
                    "defaults_complete",
                    f"{field}.param_defaults",
                    f"no default for {', '.join(missing)}",
                )
            if extra:
                found += _v(
                    "defaults_complete",
                    f"{field}.param_defaults",
                    f"{', '.join(extra)} not used in the chain",
                )
        return found

    return rule


def worked_numbers(data: dict[str, Any]) -> list[Violation]:
    """The chain is a calculation, not a description of one: it has an `=` and a number."""
    return [
        Violation(
            "worked_numbers",
            f"distractors[{i}].wrong_reasoning_chain",
            "write the actual wrong calculation with numbers and '=', not a description of it",
        )
        for i, d in enumerate(data["distractors"])
        if "=" not in d["wrong_reasoning_chain"] or not DIGIT.search(d["wrong_reasoning_chain"])
    ]


def latex(data: dict[str, Any]) -> list[Violation]:
    """Students read these in cards, so the maths must render (§8)."""
    found: list[Violation] = []
    for i, d in enumerate(data["distractors"]):
        for key in ("wrong_reasoning_chain", "how_it_catches", "fix_cue"):
            try:
                balanced_latex(d[key])
            except ValueError as exc:
                found += _v("latex", f"distractors[{i}].{key}", str(exc))
    return found


RULES = (worked_numbers, latex)


def rules_for(
    concept_id: str,
    eligible: dict[Pair, set[str]] | None = None,
    known: dict[str, list[str]] | None = None,
) -> tuple[Any, ...]:
    """The model's output and a faculty edit; the pair and slot checks need the approved L5
    and L9, so an edit checked without them is checked again on approval."""
    extra: tuple[Any, ...] = ()
    if eligible is not None:
        extra += (pairs(eligible), triggers(eligible))
    if known is not None:
        extra += (slots(known),)
    return (concept_named(concept_id), *RULES, *extra)
