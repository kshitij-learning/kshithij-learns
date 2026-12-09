"""L4, prerequisite strength (baseline §15.5 B21; doc 09), on the locked graph.

Decided with the owner on 8 Dec 2026 (baseline v0.36), a recorded deviation from doc 09:
the prerequisite edges are B10's, approved by faculty and locked with the manifest. L4 does
not draw edges; it annotates each locked edge into a concept with its strength (`hard` or
`soft`), a blocking weight and a rationale. A prerequisite the model thinks is missing is
listed for the next graph version, never written as an edge. Because the edge set is the
locked one (already acyclic, never pointing forward), "no forward edge, no cycle" holds by
construction; the rule here is that the annotated set is exactly the locked set.
"""

from typing import Any, Literal

from pydantic import Field

from kshitij.build.contract import Violation
from kshitij.kernel.models import StrictModel

LAYER = "L4"
KIND = "layer_l4"
ENTITY = "concept_prerequisites"


class Edge(StrictModel):
    from_concept_id: str = Field(min_length=1, max_length=120)
    strength: Literal["hard", "soft"]
    blocking_weight: float = Field(ge=0, le=1)
    rationale: str = Field(min_length=10, max_length=300)


class Missing(StrictModel):
    concept_id: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=10, max_length=300)


class Prerequisites(StrictModel):
    concept_id: str = Field(min_length=1, max_length=120)
    edges: list[Edge] = Field(default=[], max_length=30)
    missing: list[Missing] = Field(default=[], max_length=5)


def _v(rule: str, field: str, message: str) -> list[Violation]:
    return [Violation(rule, field, message)]


def concept_named(concept_id: str) -> Any:
    def rule(data: dict[str, Any]) -> list[Violation]:
        if data["concept_id"] == concept_id:
            return []
        return _v("concept_named", "concept_id", f"must be {concept_id!r}")

    return rule


def locked_edges(incoming: list[str]) -> Any:
    """Every locked edge into the concept is annotated once, and no other edge is."""
    locked = set(incoming)

    def rule(data: dict[str, Any]) -> list[Violation]:
        found: list[Violation] = []
        seen: set[str] = set()
        for i, e in enumerate(data["edges"]):
            a = e["from_concept_id"]
            if a not in locked:
                found += _v(
                    "locked_edges",
                    f"edges[{i}].from_concept_id",
                    f"{a} -> {data['concept_id']} is not a locked edge; list it under missing",
                )
            if a in seen:
                found += _v("locked_edges", f"edges[{i}]", f"{a} is annotated twice")
            seen.add(a)
        found += [
            Violation("locked_edges", "edges", f"{a} -> {data['concept_id']} is not annotated")
            for a in sorted(locked - seen)
        ]
        return found

    return rule


def strength_weight(data: dict[str, Any]) -> list[Violation]:
    """A hard prerequisite blocks at least as much as a soft one: hard >= 0.5 > soft."""
    found: list[Violation] = []
    for i, e in enumerate(data["edges"]):
        hard = e["strength"] == "hard"
        if hard != (e["blocking_weight"] >= 0.5):
            found += _v(
                "strength_weight",
                f"edges[{i}].blocking_weight",
                "a hard edge weighs 0.5 or more, a soft edge less than 0.5",
            )
    return found


def missing_is_new(data: dict[str, Any]) -> list[Violation]:
    found: list[Violation] = []
    annotated = {e["from_concept_id"] for e in data["edges"]}
    names = [m["concept_id"] for m in data["missing"]]
    if len(set(names)) != len(names):
        found += _v("missing_is_new", "missing", "a missing prerequisite is listed twice")
    for i, m in enumerate(data["missing"]):
        if m["concept_id"] in annotated or m["concept_id"] == data["concept_id"]:
            found += _v(
                "missing_is_new",
                f"missing[{i}].concept_id",
                f"{m['concept_id']} is already a prerequisite or is the concept itself",
            )
    return found


RULES = (strength_weight, missing_is_new)


def rules_for(concept_id: str, incoming: list[str]) -> tuple[Any, ...]:
    return (concept_named(concept_id), locked_edges(incoming), *RULES)


def edit_rules_for(concept_id: str) -> tuple[Any, ...]:
    """A faculty edit: the same rules; the locked set is checked again on approval."""
    return (concept_named(concept_id), *RULES)
