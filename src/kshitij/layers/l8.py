"""L8 diagnostic probes (baseline §15.5 B24; doc 12), reconciled to one contract (C6).

Decided with the owner on 11 Dec 2026 (baseline v0.40):

- **One call per concept** on the fill tier (Gemini 3.5 Flash-Lite, doc 12 §2), one probe
  pair per approved misconception, from the misconception records alone.
- **Structured, not "[Answer: X]" text:** a 30-second MCQ with a stem, exactly four options
  A-D, the correct label and the label the wrong belief produces; and a 2-3 minute practice
  problem with its answer. That is what a card's probe needs (B29) and what the verifier
  checks.
- **The key is checked by an independent solve** (§6.4, `layers/verify.py`): a solver with
  code execution works each probe out; a disagreement flags the item and approval refuses it
  until faculty change that probe.
- **A real MCQ** (doc 12 §6, the July 2026 run's biggest failure): options are values, not
  descriptions of reasoning; no diagram.
"""

import re
from typing import Any, Literal

from pydantic import Field

from kshitij.build.contract import Violation
from kshitij.content.cards import balanced_latex
from kshitij.kernel.models import StrictModel

LAYER = "L8"
KIND = "layer_l8"
ENTITY = "diagnostic_probes"
LABELS = ("A", "B", "C", "D")
# An option that explains itself instead of being a value (doc 12's real July 2026 output:
# "(A) t>=1 (applying the base>1 rule incorrectly)").
DESCRIBES = re.compile(
    r"\b(correct|incorrect|wrong|applying|applies|because|since|mistake|misconception|rule)\b",
    re.IGNORECASE,
)
DIAGRAM = re.compile(r"\b(figure|diagram|shown below|graph below|see the)\b", re.IGNORECASE)
Label = Literal["A", "B", "C", "D"]


class Option(StrictModel):
    label: Label
    text: str = Field(min_length=1, max_length=200)


class Probe(StrictModel):
    misconception_id: str = Field(min_length=1, max_length=120)
    stem: str = Field(min_length=20, max_length=600, description="the 30-second question")
    options: list[Option] = Field(min_length=4, max_length=4)
    correct_label: Label
    misconception_label: Label = Field(description="the option the wrong belief produces")
    practice_problem: str = Field(min_length=40, max_length=1200, description="2-3 minutes")
    practice_answer: str = Field(min_length=1, max_length=200)


class Probes(StrictModel):
    concept_id: str = Field(min_length=1, max_length=120)
    probes: list[Probe] = Field(min_length=1, max_length=12)


def _v(rule: str, field: str, message: str) -> list[Violation]:
    return [Violation(rule, field, message)]


def concept_named(concept_id: str) -> Any:
    def rule(data: dict[str, Any]) -> list[Violation]:
        if data["concept_id"] == concept_id:
            return []
        return _v("concept_named", "concept_id", f"must be {concept_id!r}")

    return rule


def covers(misconceptions: list[str]) -> Any:
    """Exactly one probe pair per approved misconception, in their order."""

    def rule(data: dict[str, Any]) -> list[Violation]:
        got = [p["misconception_id"] for p in data["probes"]]
        if got == misconceptions:
            return []
        return _v(
            "one_per_misconception",
            "probes",
            f"need one probe for each of {', '.join(misconceptions)} in that order; "
            f"got {', '.join(got) or 'none'}",
        )

    return rule


def real_mcq(data: dict[str, Any]) -> list[Violation]:
    """Four options labelled A-D once each, distinct values, not explanations; the key and
    the wrong belief's option differ; no diagram."""
    found: list[Violation] = []
    for i, p in enumerate(data["probes"]):
        field = f"probes[{i}]"
        labels = [o["label"] for o in p["options"]]
        if sorted(labels) != list(LABELS):
            found += _v("real_mcq", f"{field}.options", f"labels must be A-D once; got {labels}")
        texts = [" ".join(o["text"].lower().split()) for o in p["options"]]
        if len(set(texts)) != len(texts):
            found += _v("real_mcq", f"{field}.options", "two options have the same value")
        for o in p["options"]:
            if DESCRIBES.search(o["text"]):
                found += _v(
                    "real_mcq",
                    f"{field}.options",
                    f"option {o['label']} describes reasoning; write only the value",
                )
        if p["correct_label"] == p["misconception_label"]:
            found += _v(
                "real_mcq",
                f"{field}.misconception_label",
                "the wrong belief's option cannot be the correct one",
            )
        for key in ("stem", "practice_problem"):
            if DIAGRAM.search(p[key]):
                found += _v("no_diagram", f"{field}.{key}", "a probe needs no diagram")
    return found


def latex(data: dict[str, Any]) -> list[Violation]:
    found: list[Violation] = []
    for i, p in enumerate(data["probes"]):
        texts = [("stem", p["stem"]), ("practice_problem", p["practice_problem"]),
                 ("practice_answer", p["practice_answer"])]  # fmt: skip
        texts += [(f"options[{j}]", o["text"]) for j, o in enumerate(p["options"])]
        for key, text in texts:
            try:
                balanced_latex(text)
            except ValueError as exc:
                found += _v("latex", f"probes[{i}].{key}", str(exc))
    return found


RULES = (real_mcq, latex)


def rules_for(concept_id: str, misconceptions: list[str] | None = None) -> tuple[Any, ...]:
    extra = (covers(misconceptions),) if misconceptions is not None else ()
    return (concept_named(concept_id), *RULES, *extra)
