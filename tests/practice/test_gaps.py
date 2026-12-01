"""The gap arithmetic (B31 decision 1) on fixed inputs: each event's step, the confirm and
clear rules, no flip on one answer, and the split rules of doc 15 §5.1a."""

import pytest

from kshitij.practice import gaps
from kshitij.practice.gaps import Profile, targets, update


def run(events: list[gaps.Event], start: Profile | None = None) -> list[Profile]:
    seen = [start or Profile()]
    for event in events:
        seen.append(update(seen[-1], event))
    return seen[1:]


@pytest.mark.parametrize(
    ("event", "alpha", "beta"),
    [
        ("misconception", 2.0, 1.0),
        ("concept_fallback", 1.5, 1.0),
        ("execution_slip", 1.0, 1.0),
        ("correct", 1.0, 2.0),
        ("probe_wrong", 2.0, 1.0),
        ("probe_right", 1.0, 2.0),
    ],
)
def test_each_event_moves_the_posterior_by_its_step(
    event: gaps.Event, alpha: float, beta: float
) -> None:
    after = update(Profile(), event)

    assert (after.alpha, after.beta, after.attempts) == (alpha, beta, 1)


def test_weight_scales_the_step_and_must_be_in_range() -> None:
    assert update(Profile(), "misconception", 0.5).alpha == 1.5
    assert update(Profile(), "concept_fallback", 0.5).alpha == 1.25
    for weight in (0.0, 1.5, -1.0):
        with pytest.raises(ValueError, match="outside"):
            update(Profile(), "misconception", weight)


def test_the_trajectory_confirms_on_the_probe_and_clears_after_two_low_readings() -> None:
    """Wrong answer, wrong probe, then right answers: the B31 exit trajectory."""
    right: list[gaps.Event] = ["correct"] * 5
    steps = run(["misconception", "probe_wrong", *right])

    assert [(p.alpha, p.beta) for p in steps] == [
        (2, 1), (3, 1), (3, 2), (3, 3), (3, 4), (3, 5), (3, 6),
    ]  # fmt: skip
    assert [round(p.mean, 3) for p in steps] == [0.667, 0.75, 0.6, 0.5, 0.429, 0.375, 0.333]
    assert [p.confirmed for p in steps] == [False, True, True, True, True, True, False]
    assert [p.clear_streak for p in steps] == [0, 0, 0, 0, 0, 1, 0]


@pytest.mark.parametrize(
    "event", ["misconception", "concept_fallback", "probe_wrong", "execution_slip"]
)
def test_no_single_answer_confirms_a_gap_from_the_prior(event: gaps.Event) -> None:
    assert not update(Profile(), event).confirmed


def test_no_single_answer_confirms_even_at_a_high_mean_with_one_observation() -> None:
    # Beta(2, 1) after one wrong is 0.67, under 0.70; a heavier prior state is not reachable
    # in one step, so the minimum-evidence rule holds the line.
    assert update(Profile(alpha=1.0, beta=0.25), "probe_wrong").confirmed is False


def test_no_single_right_answer_clears_a_confirmed_gap() -> None:
    confirmed = Profile(alpha=3, beta=1, confirmed=True)
    low = Profile(alpha=2, beta=4, confirmed=True)

    assert update(confirmed, "correct").confirmed
    once = update(low, "correct")
    assert (once.confirmed, once.clear_streak) == (True, 1)
    assert update(once, "correct").confirmed is False


def test_a_reading_above_the_clear_line_resets_the_streak() -> None:
    once = update(Profile(alpha=4, beta=6, confirmed=True), "correct")
    back = update(once, "probe_wrong")

    assert once.clear_streak == 1
    assert (back.confirmed, back.clear_streak, round(back.mean, 3)) == (True, 0, 0.417)


def test_a_slip_counts_as_an_attempt_but_moves_nothing() -> None:
    low = Profile(alpha=2, beta=5, confirmed=True, clear_streak=1)
    after = update(low, "execution_slip")

    assert (after.alpha, after.beta, after.confirmed, after.clear_streak) == (2, 5, True, 1)
    assert after.attempts == 1


def test_mean_and_observations() -> None:
    assert Profile().mean == 0.5
    assert Profile().observations == 0
    assert Profile(alpha=4, beta=2).observations == 4


def test_split_rules() -> None:
    # No misconception: the question's own concept, in full.
    assert targets("Q.C", None) == [("Q.C", 1.0)]
    assert targets("Q.C", []) == [("Q.C", 1.0)]
    # Linked to the question's own concept only: ordinary single-concept error.
    assert targets("Q.C", ["Q.C"]) == [("Q.C", 1.0)]
    # Linked to one other concept: a supporting-tool failure, the primary is left clean.
    assert targets("Q.C", ["S.C"]) == [("S.C", 1.0)]
    # Linked to several: a cross-concept misconception, half weight to each.
    assert targets("Q.C", ["Z.C", "Q.C"]) == [("Q.C", 0.5), ("Z.C", 0.5)]
