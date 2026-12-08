"""B21's rules, one test per failure they exist for (baseline §6.2): L2 shapes not questions
and no counts (S1); L3 mastery with a number and the student's voice; L4 exactly the locked
edges, strength consistent with weight, missing prerequisites new."""

from typing import Any

import pytest

from kshitij.layers import l2, l3, l4
from kshitij.layers.specs import SPECS

C = "MAT.C.T.A"


def codes(rules: tuple[Any, ...], data: dict[str, Any]) -> list[str]:
    return [v.rule for rule in rules for v in rule(data)]


OVERLAY: dict[str, Any] = {
    "concept_id": C,
    "templates": [
        {
            "name": "Domain of a log",
            "shape": "A logarithm of a linear argument; find where it is defined.",
            "param_slots": ["SLOPE", "INTERCEPT"],
        }
    ],
    "difficulty": "Easy",
    "difficulty_reason": "One condition, applied once.",
}


def test_a_good_overlay_passes() -> None:
    data = l2.Overlay.model_validate(OVERLAY).model_dump(mode="json")
    assert codes(l2.rules_for(C), data) == []
    assert SPECS["L2"].validate(OVERLAY) == []


@pytest.mark.parametrize(
    "text",
    ["Asked in 3/5 papers.", "Appears 4 of 5 sessions.", "In 2 papers.", "60% of shifts."],
)  # fmt: skip
def test_l2_states_no_count(text: str) -> None:
    data = {**OVERLAY, "difficulty_reason": text}
    assert codes(l2.rules_for(C), data) == ["no_counts"]


def test_l2_templates_are_shapes_not_questions() -> None:
    question = {**OVERLAY["templates"][0], "shape": "If log(x - 2) is defined, x is in?"}
    options = {**OVERLAY["templates"][0], "shape": "Find x. Options: (A) 1 (B) 2 (C) 3."}
    assert codes(l2.rules_for(C), {**OVERLAY, "templates": [question]}) == ["shape_not_question"]
    assert codes(l2.rules_for(C), {**OVERLAY, "templates": [options]}) == ["shape_not_question"]


def test_l2_names_and_slots() -> None:
    t = OVERLAY["templates"][0]
    twice = {**OVERLAY, "templates": [t, t]}
    slots = {**OVERLAY, "templates": [{**t, "param_slots": ["SLOPE", "SLOPE", "slope"]}]}
    assert codes(l2.rules_for(C), twice) == ["distinct"]
    assert codes(l2.rules_for(C), slots) == ["distinct", "slot_name"]


def test_l2_the_model_must_give_templates_but_an_edit_may_not() -> None:
    empty: dict[str, Any] = {
        "concept_id": C,
        "templates": [],
        "difficulty": None,
        "difficulty_reason": "",
    }
    assert codes(l2.rules_for(C), empty) == ["has_templates", "has_templates"]
    assert codes(l2.edit_rules_for(C), empty) == []  # approval checks it against the counts
    assert codes(l2.rules_for("MAT.OTHER"), OVERLAY) == ["concept_named"]


def test_weightage_comes_from_the_counts() -> None:
    assert [l2.weightage(a, 5) for a in (0, 1, 2, 3, 5)] == [
        "low", "medium", "medium", "high", "high"
    ]  # fmt: skip
    assert l2.weightage(0, 0) == "low"


OBJECTIVES: dict[str, Any] = {
    "concept_id": C,
    "objectives": [
        {
            "technical": "Determine the domain of a logarithm from its argument.",
            "student_facing": "You can tell where a log makes sense.",
            "bloom": "apply",
            "mastery": "80% over the last 5 attempts",
            "weekly_volume": 3,
        }
    ],
}


def test_good_objectives_pass() -> None:
    assert codes(l3.rules_for(C), OBJECTIVES) == []
    assert SPECS["L3"].validate(OBJECTIVES) == []


def test_l3_mastery_needs_a_number_and_no_vague_words() -> None:
    o = OBJECTIVES["objectives"][0]
    for mastery in ("good understanding of logs", "a good understanding, 5 attempts"):
        data = {**OBJECTIVES, "objectives": [{**o, "mastery": mastery}]}
        assert codes(l3.rules_for(C), data) == ["mastery_has_number"]


def test_l3_speaks_to_the_student_and_differs_from_the_technical() -> None:
    o = OBJECTIVES["objectives"][0]
    third = {**OBJECTIVES, "objectives": [{**o, "student_facing": "Students find domains."}]}
    same = {**OBJECTIVES, "objectives": [{**o, "student_facing": o["technical"]}]}
    twice = {**OBJECTIVES, "objectives": [o, o]}
    assert codes(l3.rules_for(C), third) == ["student_voice"]
    assert "student_voice" in codes(l3.rules_for(C), same)
    assert codes(l3.rules_for(C), twice) == ["distinct"]
    assert SPECS["L3"].validate({**OBJECTIVES, "objectives": [{**o, "bloom": "recall"}]})


EDGE: dict[str, Any] = {"from_concept_id": "MAT.B", "strength": "hard", "blocking_weight": 0.8,
        "rationale": "Needed in every step of the method."}  # fmt: skip
PREREQS: dict[str, Any] = {"concept_id": C, "edges": [EDGE], "missing": []}


def test_good_prerequisites_pass() -> None:
    assert codes(l4.rules_for(C, ["MAT.B"]), PREREQS) == []
    assert SPECS["L4"].validate(PREREQS) == []


def test_l4_annotates_exactly_the_locked_edges() -> None:
    extra = {**PREREQS, "edges": [EDGE, {**EDGE, "from_concept_id": "MAT.Z"}]}
    twice = {**PREREQS, "edges": [EDGE, EDGE]}
    assert codes(l4.rules_for(C, ["MAT.B"]), extra) == ["locked_edges"]
    assert codes(l4.rules_for(C, ["MAT.B"]), twice) == ["locked_edges"]
    assert codes(l4.rules_for(C, ["MAT.B", "MAT.Y"]), PREREQS) == ["locked_edges"]


def test_l4_strength_matches_weight_and_missing_is_new() -> None:
    soft_heavy = {**PREREQS, "edges": [{**EDGE, "strength": "soft"}]}
    hard_light = {**PREREQS, "edges": [{**EDGE, "blocking_weight": 0.2}]}
    listed = {**PREREQS, "missing": [{"concept_id": "MAT.B", "reason": "Already drawn above."}]}
    itself = {**PREREQS, "missing": [{"concept_id": C, "reason": "The concept itself here."}]}
    m = {"concept_id": "MAT.Q", "reason": "A real gap in the graph."}
    twice = {**PREREQS, "missing": [m, m]}
    assert codes(l4.rules_for(C, ["MAT.B"]), soft_heavy) == ["strength_weight"]
    assert codes(l4.rules_for(C, ["MAT.B"]), hard_light) == ["strength_weight"]
    assert codes(l4.rules_for(C, ["MAT.B"]), listed) == ["missing_is_new"]
    assert codes(l4.rules_for(C, ["MAT.B"]), itself) == ["missing_is_new"]
    assert codes(l4.rules_for(C, ["MAT.B"]), twice) == ["missing_is_new"]
    assert SPECS["L4"].validate({**PREREQS, "edges": [{**EDGE, "blocking_weight": 2}]})
