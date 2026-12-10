"""B22's rules, one test per failure they exist for (baseline §6.2): L9 [PARAM_X] notation (the
July 2026 audit's #1 defect), slots matching the text, snake_case tokens, the past questions'
types covered, tokens inside a locked vocabulary; the vocabulary proposal covering every
template token without re-adding a locked one."""

from typing import Any

from kshitij.layers import l9, vocabulary
from kshitij.layers.specs import SPECS

C = "MAT.C.T.A"
CALIBRATION = {"easier": "A linear argument only.", "harder": "A quadratic argument instead."}


def codes(rules: tuple[Any, ...], data: dict[str, Any]) -> list[str]:
    return [v.rule for rule in rules for v in rule(data)]


def template(n: int, **changes: Any) -> dict[str, Any]:
    return {
        "name": f"Template {n}",
        "question_type": "MCQ",
        "difficulty": "Medium",
        "prompt_structure": f"Generate a JEE MCQ number {n}: given [PARAM_A] and [PARAM_B], "
        "find the eccentricity.",
        "parameter_slots": ["A", "B"],
        "difficulty_calibration": CALIBRATION,
        "required_components": ["focal_distance"],
        "bloom": "apply",
        **changes,
    }


GOOD: dict[str, Any] = {"concept_id": C, "templates": [template(1), template(2), template(3)]}


def with_first(**changes: Any) -> dict[str, Any]:
    return {**GOOD, "templates": [template(1, **changes), template(2), template(3)]}


def test_good_templates_pass() -> None:
    data = l9.Templates.model_validate(GOOD).model_dump(mode="json")
    assert codes(l9.rules_for(C), data) == []
    assert SPECS["L9"].validate(GOOD) == []
    assert l9.template_id(C, 0) == "L9.MAT.C.T.A.01"


def test_every_changing_value_is_a_param_slot() -> None:
    prose = with_first(prompt_structure="Generate a JEE MCQ about an ellipse and its foci.",
                       parameter_slots=["A"])  # fmt: skip
    other = with_first(prompt_structure="Generate a JEE MCQ: given [N], [PARAM_A] and {VALUE}, "
                       "find PARAM_B.", parameter_slots=["A"])  # fmt: skip
    latex = with_first(prompt_structure="Generate a JEE MCQ: find \\frac{a}{b} for [PARAM_A] in "
                       "[0, 1].", parameter_slots=["A"])  # fmt: skip
    assert codes(l9.rules_for(C), prose) == ["param_notation", "slots_match"]
    assert codes(l9.rules_for(C), other) == ["param_notation"]
    assert "PARAM_B, [N], {VALUE}" in str(l9.param_notation(other))
    assert codes(l9.rules_for(C), latex) == []  # LaTeX braces and intervals are not slots


def test_slots_are_exactly_the_names_in_the_text() -> None:
    missing = with_first(parameter_slots=["A"])
    extra = with_first(parameter_slots=["A", "B", "C"])
    twice = with_first(parameter_slots=["A", "B", "A"])
    lower = with_first(prompt_structure="Generate: [PARAM_A] and [PARAM_B] here.",
                       parameter_slots=["A", "B", "c"])  # fmt: skip
    assert codes(l9.rules_for(C), missing) == ["slots_match"]
    assert "used but not listed: B" in str(l9.slots_match(missing))
    assert codes(l9.rules_for(C), extra) == ["slots_match"]
    assert codes(l9.rules_for(C), twice) == ["slots_match"]
    assert codes(l9.rules_for(C), lower) == ["slot_name", "slots_match"]


def test_tokens_names_and_distinct_templates() -> None:
    bad = with_first(required_components=["Focal-Distance", "a_b", "a_b"])
    same = {**GOOD, "templates": [template(1), template(1), template(3)]}
    assert codes(l9.rules_for(C), bad) == ["token_name", "token_name"]
    assert codes(l9.rules_for(C), same) == ["distinct", "distinct"]
    assert codes(l9.rules_for("MAT.OTHER"), GOOD) == ["concept_named"]
    assert SPECS["L9"].validate({**GOOD, "templates": GOOD["templates"][:2]})  # 3 to 5


def test_templates_cover_the_past_questions_types() -> None:
    both = {"mcq": 2, "numeric": 1}
    assert codes(l9.rules_for(C, both), GOOD) == ["covers_types"]
    assert codes(l9.rules_for(C, both), with_first(question_type="numeric")) == []
    assert codes(l9.rules_for(C, {"mcq": 0, "numeric": 0}), GOOD) == []


def test_after_the_lock_tokens_come_from_it() -> None:
    rule = l9.in_vocabulary({"focal_distance"}, 1)
    assert rule(GOOD) == []
    (found,) = rule(with_first(required_components=["focal_distance", "new_thing"]))
    assert "'new_thing' is not in locked vocabulary v1" in found.text()


PROPOSAL: dict[str, Any] = {
    "subject": "Mathematics",
    "scope_id": "MAT.C",
    "additions": [{"token": "focal_distance", "definition": "The distance to a focus is used."}],
    "aliases": [{"from_token": "focus_distance", "to_token": "focal_distance"}],
}


def test_a_good_proposal_passes() -> None:
    rules = (vocabulary.named("Mathematics", "MAT.C"), vocabulary.well_formed,
             vocabulary.covers(set(), {"focal_distance", "focus_distance"}))  # fmt: skip
    assert codes(rules, PROPOSAL) == []
    assert vocabulary.validate(PROPOSAL) == []


def test_every_template_token_is_kept_or_aliased_once() -> None:
    used = {"focal_distance", "focus_distance", "eccentricity"}
    (missing,) = vocabulary.covers(set(), used)(PROPOSAL)
    assert "add or alias: eccentricity" in missing.text()
    dangling = {**PROPOSAL, "aliases": [{"from_token": "focus_distance", "to_token": "nowhere"}]}
    assert codes((vocabulary.covers(set(), used - {"eccentricity"}),), dangling) == ["covers"]
    stranger = {**PROPOSAL, "aliases": [{"from_token": "unused", "to_token": "focal_distance"}]}
    assert "not a template token" in str(vocabulary.covers(set(), {"focal_distance"})(stranger))
    kept = {**PROPOSAL, "aliases": [{"from_token": "focal_distance", "to_token": "x_y"}]}
    assert "is kept, so it cannot be aliased" in str(
        vocabulary.covers({"x_y"}, {"focal_distance"})(kept)
    )
    empty = {**PROPOSAL, "additions": [], "aliases": []}
    assert "the first version needs at least one token" in str(
        vocabulary.covers(set(), set())(empty)
    )


def test_a_locked_token_is_never_proposed_again() -> None:
    locked = {"focal_distance"}
    again = {**PROPOSAL, "aliases": []}
    assert codes((vocabulary.covers(locked, {"focal_distance"}),), again) == ["covers"]
    to_locked = {**PROPOSAL, "additions": []}  # an alias may point at a locked token
    assert codes((vocabulary.covers(locked, {"focus_distance"}),), to_locked) == []


def test_proposal_shape() -> None:
    snake = {"token": "Not-Snake", "definition": "Some definition here."}
    itself = {"from_token": "a_b", "to_token": "a_b"}
    bad = {**PROPOSAL, "additions": [*PROPOSAL["additions"] * 2, snake],
           "aliases": [*PROPOSAL["aliases"] * 2, itself]}  # fmt: skip
    assert codes((vocabulary.well_formed,), bad) == ["token_name", "well_formed", "well_formed",
                                                     "well_formed"]  # fmt: skip
    assert codes((vocabulary.named("Physics", "MAT.C"),), PROPOSAL) == ["named"]
    assert vocabulary.validate({**PROPOSAL, "extra": 1})
