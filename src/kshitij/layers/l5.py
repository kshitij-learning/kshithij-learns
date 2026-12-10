"""L5 misconceptions (baseline §15.5 B23; doc 10), reconciled to one contract (C6).

Decided with the owner on 10 Dec 2026 (baseline v0.38):

- **All nine fields of doc 10's table** in one schema: the old prompt emitted six fields
  against a nine-field table. `paper_evidence` is the list of keyed past questions the
  misconception is seen in, each one of the questions the prompt was shown.
- **Up to 12 per concept, no floor.** Doc 10's "at least 38" is a Mathematics-only target
  that makes a model pad; the baseline dropped the floor.
- **Trigger features from the locked vocabulary only** (doc 10 Step 0). When no locked token
  fits, the model names the gap in `vocabulary_gaps` instead of inventing a token, and ops
  can propose the next vocabulary version.
- **Severity is estimated** from how often a wrong option recurs in the papers, on four
  levels, until student answers can measure it.
"""

import re
from typing import Any, Literal

from pydantic import Field

from kshitij.build.contract import Violation
from kshitij.kernel.models import StrictModel

LAYER = "L5"
KIND = "layer_l5"
ENTITY = "misconceptions"
MAX_PER_CONCEPT = 12
MAX_QUESTIONS = 20  # keyed past questions sent per concept: the newest first
WORD = re.compile(r"[a-z0-9]+")
SAME_AS = 0.85  # word overlap above which two statements say the same thing

Severity = Literal["Critical", "High", "Medium", "Low"]


class Misconception(StrictModel):
    statement: str = Field(min_length=15, max_length=400, description="the wrong belief")
    correct_conception: str = Field(min_length=15, max_length=400)
    why_held: str = Field(min_length=10, max_length=300)
    symptom: str = Field(min_length=10, max_length=300, description="the wrong answer it gives")
    paper_evidence: list[str] = Field(max_length=6, description="question ids it is seen in")
    remediation: str = Field(min_length=15, max_length=500)
    student_friendly_explanation: str = Field(min_length=15, max_length=500)
    trigger_features: list[str] = Field(min_length=1, max_length=3)
    severity: Severity


class Misconceptions(StrictModel):
    concept_id: str = Field(min_length=1, max_length=120)
    misconceptions: list[Misconception] = Field(min_length=1, max_length=MAX_PER_CONCEPT)
    vocabulary_gaps: list[str] = Field(default_factory=list, max_length=6)


def misconception_id(concept_id: str, position: int) -> str:
    return f"MIS.{concept_id}.{position + 1:02d}"


def words(text: str) -> set[str]:
    return set(WORD.findall(text.lower()))


def overlap(a: str, b: str) -> float:
    x, y = words(a), words(b)
    return len(x & y) / len(x | y) if x | y else 1.0


def concept_named(concept_id: str) -> Any:
    def rule(data: dict[str, Any]) -> list[Violation]:
        if data["concept_id"] == concept_id:
            return []
        return [Violation("concept_named", "concept_id", f"must be {concept_id!r}")]

    return rule


def contrasts(data: dict[str, Any]) -> list[Violation]:
    """The correct conception answers the wrong belief; it does not restate it."""
    return [
        Violation(
            "contrasts",
            f"misconceptions[{i}].correct_conception",
            "says the same as the statement; state the correct rule it contradicts",
        )
        for i, m in enumerate(data["misconceptions"])
        if overlap(m["statement"], m["correct_conception"]) >= SAME_AS
    ]


def distinct(data: dict[str, Any]) -> list[Violation]:
    """No two misconceptions state the same wrong belief."""
    found: list[Violation] = []
    items = data["misconceptions"]
    for i, m in enumerate(items):
        for j in range(i):
            if overlap(m["statement"], items[j]["statement"]) >= SAME_AS:
                found.append(
                    Violation(
                        "distinct",
                        f"misconceptions[{i}].statement",
                        f"repeats misconceptions[{j}]; merge them",
                    )
                )
                break
    return found


def gaps_named(data: dict[str, Any]) -> list[Violation]:
    return [
        Violation("gaps_named", f"vocabulary_gaps[{i}]", "describe the missing feature")
        for i, g in enumerate(data["vocabulary_gaps"])
        if len(g.strip()) < 10 or len(g) > 200
    ]


def in_vocabulary(locked: set[str], version: int) -> Any:
    """Every trigger feature is a token of the locked vocabulary (doc 10 Step 0)."""

    def rule(data: dict[str, Any]) -> list[Violation]:
        found = []
        for i, m in enumerate(data["misconceptions"]):
            for t in m["trigger_features"]:
                if t not in locked:
                    found.append(
                        Violation(
                            "in_vocabulary",
                            f"misconceptions[{i}].trigger_features",
                            f"{t!r} is not in locked vocabulary v{version}; use a locked "
                            "token, or name the gap in vocabulary_gaps",
                        )
                    )
            if len(set(m["trigger_features"])) != len(m["trigger_features"]):
                found.append(
                    Violation(
                        "in_vocabulary",
                        f"misconceptions[{i}].trigger_features",
                        "lists a token twice",
                    )
                )
        return found

    return rule


def evidence_known(allowed: set[str]) -> Any:
    """Evidence cites only keyed past questions of this concept, the ones the prompt showed."""

    def rule(data: dict[str, Any]) -> list[Violation]:
        found = []
        for i, m in enumerate(data["misconceptions"]):
            for q in m["paper_evidence"]:
                if q not in allowed:
                    found.append(
                        Violation(
                            "evidence_known",
                            f"misconceptions[{i}].paper_evidence",
                            f"{q!r} is not a keyed past question of this concept",
                        )
                    )
            if len(set(m["paper_evidence"])) != len(m["paper_evidence"]):
                found.append(
                    Violation(
                        "evidence_known",
                        f"misconceptions[{i}].paper_evidence",
                        "cites a question twice",
                    )
                )
        return found

    return rule


RULES = (contrasts, distinct, gaps_named)


def rules_for(
    concept_id: str,
    locked: set[str] | None = None,
    version: int = 0,
    allowed: set[str] | None = None,
) -> tuple[Any, ...]:
    """The model's output and a faculty edit. The vocabulary and the evidence need the
    database, so an edit checked without them is checked again on approval."""
    extra: tuple[Any, ...] = ()
    if locked is not None:
        extra += (in_vocabulary(locked, version),)
    if allowed is not None:
        extra += (evidence_known(allowed),)
    return (concept_named(concept_id), *RULES, *extra)
