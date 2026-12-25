"""The diagnostic card contract (baseline §6.5 C1, C3, C4; B29).

A card is compiled before it is served, one per wrong option (and one per numeric question),
so the runtime returns it with one indexed read and no model call. There are three types,
and a wrong answer always gets one of them, never nothing (C4):

- `misconception`: the option comes from a known wrong belief. What you calculated, why it
  felt right, the belief and the fix, up to two prerequisite hints, a probe.
- `execution_slip`: the option comes from a careless step, not a belief ("you just slipped on
  this step"). It must not move the gap profile towards a confirmed gap (B31).
- `concept_fallback`: a numeric question (C3), or an option not mapped to a misconception yet.
  The solution path, the concept's top misconceptions, a probe.

Every text field is checked for balanced LaTeX before anything is stored (§8). B25 compiles
real cards against this same contract; B30 serves either without knowing which it is.
"""

import datetime
import re
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, TypeAdapter, model_validator

from kshitij.kernel.models import StrictModel

INLINE = re.compile(r"(?<!\\)\$")


def balanced_latex(text: str) -> str:
    """Refuse text whose math delimiters or braces do not pair up, so nothing half-rendered
    reaches a student. `\\$` is a literal dollar."""
    if text != text.strip() or not text:
        raise ValueError("text must be non-empty, without leading or trailing space")
    if len(INLINE.findall(text.replace("$$", ""))) % 2 or text.count("$$") % 2:
        raise ValueError("unbalanced $ delimiters")
    for opening, closing in (("\\(", "\\)"), ("\\[", "\\]")):
        depth = 0
        for token in re.findall(re.escape(opening) + "|" + re.escape(closing), text):
            depth += 1 if token == opening else -1
            if depth < 0 or depth > 1:
                raise ValueError(f"unbalanced {opening} {closing}")
        if depth:
            raise ValueError(f"unbalanced {opening} {closing}")
    depth = 0
    for char in re.sub(r"\\[{}]", "", text):
        depth += {"{": 1, "}": -1}.get(char, 0)
        if depth < 0:
            raise ValueError("unbalanced braces")
    if depth:
        raise ValueError("unbalanced braces")
    return text


# What is left of a LaTeX command whose backslash was read as a JSON escape: `\times` becomes a
# tab and "imes", `\frac` a form feed and "rac", `\neq` a new line and "eq". A new line is fine by
# itself, so only leftovers that are not words or variables count after one.
GARBLED = re.compile(r"[\x00-\x09\x0b-\x1f\x7f]|\n(?=(?:eq|abla|otin|warrow|earrow)\b)")


def garbled(data: object, path: str = "") -> list[str]:
    """The fields under `data` holding a LaTeX command that lost its backslash. Checked when a
    match is reviewed and when cards are compiled, not when a card is read: a published card
    is frozen, and refusing it would take its whole version away from students."""
    if isinstance(data, str):
        return [path] if GARBLED.search(data) else []
    if isinstance(data, dict):
        return [f for k, v in data.items() for f in garbled(v, f"{path}.{k}" if path else str(k))]
    if isinstance(data, list):
        return [f for i, v in enumerate(data) for f in garbled(v, f"{path}[{i}]")]
    return []


Text = Annotated[str, Field(max_length=2000), AfterValidator(balanced_latex)]
Label = Annotated[str, Field(pattern=r"^[A-D]$")]
ConceptId = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9_.]{2,80}$")]


class PrereqHint(StrictModel):
    concept_id: ConceptId
    name: Text
    why: Text


class ProbeOption(StrictModel):
    label: Label
    text: Text


class Probe(StrictModel):
    """A 30-second check (L8). Its key travels with it, so an answer can be marked (B31)."""

    probe_id: int = Field(ge=1)
    misconception_id: ConceptId | None
    prompt: Text
    options: list[ProbeOption] = Field(min_length=2, max_length=4)
    correct_label: Label

    @model_validator(mode="after")
    def _keyed(self) -> "Probe":
        labels = [o.label for o in self.options]
        if len(set(labels)) != len(labels):
            raise ValueError("probe option labels repeat")
        if self.correct_label not in labels:
            raise ValueError("the correct label is not one of the options")
        return self


class Provenance(StrictModel):
    """Why this card (§9.3): option -> misconception -> template -> content_version, and who
    approved it. Fixture cards say so, and name who checked them."""

    content_version: str
    fixture: bool
    misconception_id: ConceptId | None
    distractor_template_id: str | int | None  # L6+7 ids are text (B24: DT.<concept>.NN)
    approved_by: str = Field(min_length=1, max_length=200)
    approved_at: datetime.date | None


class SlipPattern(StrictModel):
    pattern_id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,60}$")
    name: Text


class TopMisconception(StrictModel):
    misconception_id: ConceptId
    statement: Text  # the wrong belief, which the tutor reads
    # What to remember instead, which the student reads; cards before B48 have none.
    correct_idea: Text | None = None


class Common(StrictModel):
    concept_id: ConceptId
    concept_name: Text
    provenance: Provenance


class MisconceptionCard(Common):
    card_type: Literal["misconception"]
    misconception_id: ConceptId
    what_you_calculated: Text
    why_it_felt_right: Text
    root_belief: Text
    how_to_fix: Text
    prereq_hints: list[PrereqHint] = Field(max_length=2)
    probe: Probe

    @model_validator(mode="after")
    def _one_misconception(self) -> "MisconceptionCard":
        if self.provenance.misconception_id != self.misconception_id or (
            self.probe.misconception_id not in (self.misconception_id, None)
        ):
            raise ValueError("the card, its provenance and its probe name different misconceptions")
        return self


class ExecutionSlipCard(Common):
    card_type: Literal["execution_slip"]
    slip_pattern: SlipPattern
    what_happened: Text
    correct_step: Text


class ConceptFallbackCard(Common):
    card_type: Literal["concept_fallback"]
    reason: Literal["numeric", "unmapped_option"]
    solution_path: list[Text] = Field(min_length=1, max_length=8)
    top_misconceptions: list[TopMisconception] = Field(max_length=3)
    prereq_hints: list[PrereqHint] = Field(max_length=2)
    probe: Probe | None


Card = Annotated[
    MisconceptionCard | ExecutionSlipCard | ConceptFallbackCard,
    Field(discriminator="card_type"),
]
CARD = TypeAdapter(Card)


def parse_card(data: object) -> MisconceptionCard | ExecutionSlipCard | ConceptFallbackCard:
    """Validate a card (a dict or JSON text) against the contract."""
    return CARD.validate_json(data) if isinstance(data, str | bytes) else CARD.validate_python(data)
