"""L1 back-links (baseline §15.5 B25; doc 00 §4 step 10): which misconception branches off
which step of the concept's approved solution path.

Decided with the owner on 11 Dec 2026 (baseline v0.40): one fill-tier call per concept
proposes the placement and faculty review it as one item; approval writes each step's
`wrong_branches` into the approved factsheet. L9's `wrong_option_sources` need no model: they
are filled from the approved L6+7 templates when those are approved (`apply_l6`).
"""

from typing import Any

from pydantic import Field

from kshitij.build.contract import Violation
from kshitij.kernel.models import StrictModel

LAYER = "L1B"
KIND = "layer_l1b"
ENTITY = "concept_factsheets"


class Branch(StrictModel):
    step_id: str = Field(min_length=2, max_length=4)
    misconception_ids: list[str] = Field(min_length=1, max_length=8)


class BackLinks(StrictModel):
    concept_id: str = Field(min_length=1, max_length=120)
    branches: list[Branch] = Field(max_length=25)


def _v(rule: str, field: str, message: str) -> list[Violation]:
    return [Violation(rule, field, message)]


def concept_named(concept_id: str) -> Any:
    def rule(data: dict[str, Any]) -> list[Violation]:
        if data["concept_id"] == concept_id:
            return []
        return _v("concept_named", "concept_id", f"must be {concept_id!r}")

    return rule


def once(data: dict[str, Any]) -> list[Violation]:
    """A step is listed once, and a misconception branches off one step."""
    steps = [b["step_id"] for b in data["branches"]]
    found = (
        _v("once", "branches", "a step is listed twice") if len(set(steps)) != len(steps) else []
    )
    placed = [m for b in data["branches"] for m in b["misconception_ids"]]
    twice = sorted({m for m in placed if placed.count(m) > 1})
    if twice:
        found += _v("once", "branches", f"placed at more than one step: {', '.join(twice)}")
    return found


def known(steps: list[str], misconceptions: list[str]) -> Any:
    """Steps of the approved solution path, misconceptions approved for the concept, and every
    misconception placed."""

    def rule(data: dict[str, Any]) -> list[Violation]:
        found: list[Violation] = []
        for i, b in enumerate(data["branches"]):
            if b["step_id"] not in steps:
                found += _v("known_step", f"branches[{i}].step_id",
                            f"{b['step_id']!r} is not a step of the approved path")  # fmt: skip
            unknown = [m for m in b["misconception_ids"] if m not in misconceptions]
            if unknown:
                found += _v("known_misconception", f"branches[{i}].misconception_ids",
                            f"not approved for this concept: {', '.join(unknown)}")  # fmt: skip
        placed = {m for b in data["branches"] for m in b["misconception_ids"]}
        missing = [m for m in misconceptions if m not in placed]
        if missing:
            found += _v("all_placed", "branches", f"not placed: {', '.join(missing)}")
        return found

    return rule


def rules_for(
    concept_id: str, steps: list[str] | None = None, misconceptions: list[str] | None = None
) -> tuple[Any, ...]:
    extra = (known(steps, misconceptions),) if steps is not None and misconceptions else ()
    return (concept_named(concept_id), once, *extra)
