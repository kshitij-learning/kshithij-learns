"""B20: the L1 contract's rules, on their own (C6: one contract for prompt, rules and table)."""

import copy
from typing import Any

from kshitij.layers import l1
from kshitij.layers.specs import SPECS

validate = SPECS["L1"].validate

GOOD: dict[str, Any] = {
    "concept_id": "MAT.C.T.A",
    "definitions": [{"term": "Domain", "text": "The set of inputs where $f$ is defined."}],
    "formulae": [
        {"id": "F1", "name": "Log rule", "latex": "$\\log_a x$ needs $x > 0$", "conditions": ""},
        {"id": "F2", "name": "Root rule", "latex": "$\\sqrt{g(x)}$ needs $g(x) \\ge 0$",
         "conditions": "real roots"},
    ],
    "no_formulae_reason": "",
    "solution_path": [
        {"id": "S1", "parent": "", "action": "List every restriction.", "uses": [],
         "wrong_branches": []},
        {"id": "S2", "parent": "S1", "action": "A logarithm: argument positive.", "uses": ["F1"],
         "wrong_branches": []},
        {"id": "S3", "parent": "S1", "action": "A root: radicand non-negative.", "uses": ["F2"],
         "wrong_branches": []},
    ],
    "traps": ["Using $\\ge$ where $>$ is needed.", "Forgetting the base condition."],
}  # fmt: skip


def broken(change: Any) -> list[str]:
    sheet = copy.deepcopy(GOOD)
    change(sheet)
    data = l1.Factsheet.model_validate(sheet).model_dump(mode="json")
    return [v.rule for rule in l1.rules_for("MAT.C.T.A") for v in rule(data)]


def test_a_good_factsheet_passes() -> None:
    assert broken(lambda s: None) == []
    assert validate(GOOD) == []


def test_it_must_name_its_own_concept() -> None:
    assert broken(lambda s: s.update(concept_id="MAT.C.T.B")) == ["concept_named"]


def test_formulae_or_a_reason_but_not_both() -> None:
    def none(s: dict[str, Any]) -> None:
        s["formulae"] = []
        for step in s["solution_path"]:
            step["uses"] = []

    assert broken(none) == ["formulae_or_reason"]

    def reason(s: dict[str, Any]) -> None:
        none(s)
        s["no_formulae_reason"] = "A definition only."

    assert broken(reason) == []
    assert broken(lambda s: s.update(no_formulae_reason="None needed.")) == ["formulae_or_reason"]


def test_ids_are_well_formed_and_unique() -> None:
    def twice(s: dict[str, Any]) -> None:
        s["solution_path"][2]["id"] = "S2"

    assert broken(lambda s: s["formulae"][0].update(id="X1")) == [
        "ids",
        "formulae_used",
        "formulae_used",
    ]
    assert "ids" in broken(twice)


def test_the_path_is_one_tree_rooted_first() -> None:
    def forward(s: dict[str, Any]) -> None:
        s["solution_path"][1]["parent"] = "S3"  # a parent listed later: could be a cycle

    def two_roots(s: dict[str, Any]) -> None:
        s["solution_path"][2]["parent"] = ""

    assert broken(forward) == ["tree"]
    assert broken(two_roots) == ["tree"]


def test_every_formula_is_used_and_every_use_is_a_formula() -> None:
    assert broken(lambda s: s["solution_path"][2].update(uses=[])) == ["formulae_used"]
    assert broken(lambda s: s["solution_path"][2].update(uses=["F2", "F9"])) == ["formulae_used"]


def test_wrong_branches_wait_for_l5() -> None:
    assert broken(lambda s: s["solution_path"][1].update(wrong_branches=["MIS.1"])) == [
        "no_wrong_branches"
    ]


def test_traps_differ_and_latex_pairs_up() -> None:
    assert broken(lambda s: s.update(traps=["Same slip.", "same  slip."])) == ["traps_distinct"]
    assert broken(lambda s: s["definitions"][0].update(text="Unpaired $x.")) == ["latex"]
    assert broken(lambda s: s["formulae"][1].update(conditions="$\\frac{1}{2$")) == ["latex"]


def test_the_schema_bounds_hold() -> None:
    one_trap = copy.deepcopy(GOOD)
    one_trap["traps"] = ["Only one."]
    assert validate(one_trap)[0].startswith("1 validation error")
    assert validate({**GOOD, "extra": 1})[0].startswith("1 validation error")


def test_a_question_reads_with_its_answer_marked() -> None:
    mcq = l1.question_block(
        1,
        ("Q", "JEE_APR26_4S2", "Section A", "MCQ", "Find the domain.", "B"),
        [("A", "$x > 0$", False), ("B", "$x \\ge 0$", True)],
    )
    numeric = l1.question_block(2, ("Q", None, None, "numeric", "How many?", "4"), [])
    assert mcq.splitlines()[2].endswith("[correct]")
    assert "section ?" in numeric
    assert numeric.endswith("Answer: 4")
