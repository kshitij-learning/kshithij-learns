"""The gap profile's arithmetic (baseline §3, doc 15 §5.1a, M4; B31 decision 1).

Each (student, concept) holds Beta(alpha, beta) over "this student has a gap here", starting
from Beta(1, 1). Evidence of a gap adds to alpha, evidence against it adds to beta:

    wrong answer, misconception card       alpha += 1
    wrong answer, concept fallback card    alpha += 0.5   (no specific belief named)
    wrong answer, execution slip card      no change      (recorded, not counted)
    right answer                           beta  += 1
    probe answered wrong / right           alpha += 1 / beta += 1

A gap is confirmed when the mean alpha / (alpha + beta) reaches 0.70 with at least two
observations behind it, and cleared only after two consecutive observations at or below 0.40.
So one answer never flips the flag either way (doc 02: "never flips a hard boolean flag on one
answer"), and the band between the thresholds keeps it from flickering.

Which concepts an event updates follows doc 15 §5.1a: a misconception linked to several
concepts updates each at half weight; one linked to a single concept other than the
question's updates only that concept; otherwise the question's own concept is updated.
This module is pure; `kshitij.practice.gap_store` applies it to the database.
"""

from dataclasses import dataclass, replace
from typing import Literal

Event = Literal[
    "misconception", "concept_fallback", "execution_slip", "correct", "probe_wrong", "probe_right"
]

PRIOR = 1.0
CONFIRM_AT = 0.70
CLEAR_AT = 0.40
MIN_OBSERVATIONS = 2.0
CLEAR_STREAK = 2

# (to alpha, to beta) per unit of weight.
STEP: dict[Event, tuple[float, float]] = {
    "misconception": (1.0, 0.0),
    "concept_fallback": (0.5, 0.0),
    "execution_slip": (0.0, 0.0),
    "correct": (0.0, 1.0),
    "probe_wrong": (1.0, 0.0),
    "probe_right": (0.0, 1.0),
}


@dataclass(frozen=True)
class Profile:
    alpha: float = PRIOR
    beta: float = PRIOR
    confirmed: bool = False
    clear_streak: int = 0
    attempts: int = 0

    @property
    def mean(self) -> float:
        """The probability of a gap: alpha / (alpha + beta)."""
        return self.alpha / (self.alpha + self.beta)

    @property
    def observations(self) -> float:
        """How much evidence is behind the mean (the concentration less the prior)."""
        return self.alpha + self.beta - 2 * PRIOR


def update(profile: Profile, event: Event, weight: float = 1.0) -> Profile:
    """The profile after one event. A slip moves nothing but is still an attempt."""
    if not 0 < weight <= 1:
        raise ValueError(f"weight {weight} is outside (0, 1]")
    to_alpha, to_beta = STEP[event]
    moved = replace(
        profile,
        alpha=profile.alpha + to_alpha * weight,
        beta=profile.beta + to_beta * weight,
        attempts=profile.attempts + 1,
    )
    if to_alpha == to_beta == 0:
        return moved
    if not moved.confirmed:
        confirmed = moved.mean >= CONFIRM_AT and moved.observations >= MIN_OBSERVATIONS
        return replace(moved, confirmed=confirmed, clear_streak=0)
    if moved.mean > CLEAR_AT:
        return replace(moved, clear_streak=0)
    streak = moved.clear_streak + 1
    if streak >= CLEAR_STREAK:
        return replace(moved, confirmed=False, clear_streak=0)
    return replace(moved, clear_streak=streak)


def targets(question_concept: str, linked: list[str] | None) -> list[tuple[str, float]]:
    """(concept, weight) pairs an event updates (doc 15 §5.1a). `linked` is the
    misconception's concepts, or None when the event names no misconception."""
    if not linked:
        return [(question_concept, 1.0)]
    if len(linked) > 1:
        return [(c, 0.5) for c in sorted(set(linked))]
    return [(linked[0], 1.0)]
