"""B24-B25 rules without a database: L6+7 pairs, triggers and slots; L8 probes; L1
back-links; option-match outcomes; the waiting bulkhead; the key verifier's flags."""

import asyncio
from typing import Any

import pytest

from kshitij.content import matching
from kshitij.layers import l1b, l8, l67, verify
from kshitij.resilience.bulkhead import Bulkhead
from kshitij.resilience.errors import BulkheadFull

CID = "MAT.CON.A"
M1, M2, T1, T2 = "MIS.MAT.CON.A.01", "MIS.MAT.CON.A.02", "QT.A.01", "QT.A.02"


def codes(rules: tuple[Any, ...], data: dict[str, Any]) -> list[str]:
    return [v.rule for rule in rules for v in rule(data)]


def distractor(mid: str = M1, tid: str = T1, **over: Any) -> dict[str, Any]:
    return {
        "misconception_id": mid,
        "question_type_id": tid,
        "trigger_condition": ["domain_condition"],
        "wrong_reasoning_chain": "Keeps [PARAM_BASE] = 1 and writes $1 - 1 = 0$, so accepts it.",
        "how_it_catches": "One looks like an ordinary base.",
        "fix_cue": "Can a log have base one?",
        "param_defaults": [{"slot": "BASE", "value": "1"}],
        "report_display_priority": "HIGH",
        **over,
    }


def test_l6_needs_each_eligible_pair_once_with_shared_tokens_and_known_slots() -> None:
    eligible = {(M1, T1): {"domain_condition"}, (M2, T1): {"log_argument"}}
    known = {T1: ["BASE"], T2: ["X"]}
    rules = l67.rules_for(CID, eligible, known)
    good = {"concept_id": CID, "distractors": [
        distractor(), distractor(M2, trigger_condition=["log_argument"])]}  # fmt: skip
    assert codes(rules, good) == []
    bad = {"concept_id": "OTHER", "distractors": [
        distractor(), distractor(), distractor(M2, T2),
        distractor(trigger_condition=["made_up"], wrong_reasoning_chain="Uses {LOWER} wrongly.",
                   param_defaults=[{"slot": "lower", "value": "1"}]),
    ]}  # fmt: skip
    found = codes(rules, bad)
    for code in ("concept_named", "pair_once", "pair_eligible", "pairs_covered",
                 "trigger_shared", "param_notation", "slot_name", "defaults_complete",
                 "worked_numbers"):  # fmt: skip
        assert code in found, code
    unknown = {
        "concept_id": CID,
        "distractors": [
            distractor(wrong_reasoning_chain="Takes [PARAM_Y] = 2 so $2 = 2$."),
            distractor(M2, trigger_condition=["log_argument"], how_it_catches="An open $ sign."),
        ],
    }
    assert sorted(codes(rules, unknown)) == ["defaults_complete", "defaults_complete", "latex",
                                             "slot_match"]  # fmt: skip
    assert l67.template_id(CID, 0) == f"DT.{CID}.01"


def probe(mid: str = M1, **over: Any) -> dict[str, Any]:
    return {
        "misconception_id": mid,
        "stem": "For which $x$ is $\\log_2(x - 3)$ defined?",
        "options": [
            {"label": lbl, "text": f"${v}$"} for lbl, v in zip("ABCD", (4, 3, 2, 1), strict=True)
        ],
        "correct_label": "A",
        "misconception_label": "B",
        "practice_problem": "Count the integers $x$ with $0 < x < 10$ and $\\log_2(x - 3) < 2$.",
        "practice_answer": "3",
        **over,
    }


def test_l8_probes_are_real_keyed_mcqs_one_per_misconception() -> None:
    rules = l8.rules_for(CID, [M1, M2])
    assert codes(rules, {"concept_id": CID, "probes": [probe(), probe(M2)]}) == []
    explained = [{"label": "A", "text": "$4$ (applying the rule wrongly)"},
                 {"label": "A", "text": "$3$"}, {"label": "C", "text": "$3$"},
                 {"label": "D", "text": "$1$"}]  # fmt: skip
    bad = {"concept_id": CID, "probes": [
        probe(options=explained, misconception_label="A",
              stem="Using the diagram shown, find the value of $x$ for the curve.")]}  # fmt: skip
    found = codes(rules, bad)
    assert found.count("real_mcq") == 4
    assert "one_per_misconception" in found
    assert "no_diagram" in found


def test_back_links_place_every_misconception_once_on_a_known_step() -> None:
    rules = l1b.rules_for(CID, ["S1", "S2"], [M1, M2])
    good = {
        "concept_id": CID,
        "branches": [
            {"step_id": "S1", "misconception_ids": [M1]},
            {"step_id": "S2", "misconception_ids": [M2]},
        ],
    }
    assert codes(rules, good) == []
    bad = {"concept_id": CID, "branches": [
        {"step_id": "S1", "misconception_ids": [M1]}, {"step_id": "S1", "misconception_ids": [M1]},
        {"step_id": "S9", "misconception_ids": ["MIS.OTHER.01"]}]}  # fmt: skip
    found = codes(rules, bad)
    for code in ("once", "known_step", "known_misconception", "all_placed"):
        assert code in found, code
    assert len(l1b.rules_for(CID)) == 2  # without the approved records, the shape only


def diagnosis(label: str, kind: str, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"label": label, "kind": kind, "misconception_id": "",
                            "distractor_template_id": "", "slip_pattern": "", "confidence": 0.9,
                            "reasoning": "Checked by solving.", "what_you_calculated": "",
                            "params": [], "what_happened": "", "correct_step": ""}  # fmt: skip
    return {**base, **over}


def test_option_matches_are_conservative_and_complete() -> None:
    known = matching.Known(["A", "C", "D"], {M1}, {f"DT.{CID}.01": (M1, ["BASE"])})
    rules = matching.rules_for("Q1", known)
    good = {"question_id": "Q1", "options": [
        diagnosis("A", "misconception", misconception_id=M1,
                  distractor_template_id=f"DT.{CID}.01", what_you_calculated="You took $1$.",
                  params=[{"slot": "BASE", "value": "1"}]),
        diagnosis("C", "execution_slip", slip_pattern="sign_error", what_happened="A sign.",
                  correct_step="Keep it."),
        diagnosis("D", "unmapped", confidence=0.1)]}  # fmt: skip
    assert codes(rules, good) == []
    assert matching.validate(good) == []
    bad = {"question_id": "Q2", "options": [
        diagnosis("A", "misconception", misconception_id="MIS.X.01", confidence=0.6,
                  distractor_template_id="DT.X.01", what_you_calculated="You took $1."),
        diagnosis("C", "execution_slip", slip_pattern="made_up", what_happened="x",
                  correct_step="y"),
        diagnosis("B", "unmapped", what_happened="should be empty"),
    ]}  # fmt: skip
    found = codes(rules, bad)
    for code in ("question_named", "threshold", "known_slip", "fields", "latex", "options",
                 "known_misconception", "known_template"):  # fmt: skip
        assert code in found, code
    wrong_owner = matching.Known(["A"], {M1, M2}, {"DT.2": (M2, ["X"])})
    owned = {"question_id": "Q1", "options": [diagnosis(
        "A", "misconception", misconception_id=M1, distractor_template_id="DT.2",
        what_you_calculated="You took $1$.", params=[{"slot": "Y", "value": "1"}])]}  # fmt: skip
    assert codes((matching.against(wrong_owner),), owned) == ["known_template", "slot_match"]
    assert matching.validate({"question_id": 1}) != []
    slip = diagnosis("C", "execution_slip", slip_pattern="sign_error", what_happened="A sign.",
                     correct_step="$2 \times 3$")  # fmt: skip
    lost = {**good, "options": [good["options"][0], slip, good["options"][2]]}
    assert codes(rules, lost) == ["garbled"]
    assert "options[1].correct_step" in matching.validate(lost)[0]


def test_a_waiting_bulkhead_queues_instead_of_refusing() -> None:
    async def run() -> tuple[str, list[int]]:
        head, done = Bulkhead("t", 1), []
        gate = asyncio.Event()

        async def slow() -> int:
            await gate.wait()
            return 1

        first = asyncio.create_task(head.call(slow))
        await asyncio.sleep(0)
        try:
            await head.call(slow)
            refused = "no"
        except BulkheadFull:
            refused = "yes"
        waiting = asyncio.create_task(head.call(slow, wait=True))
        await asyncio.sleep(0)
        gate.set()
        done += [await first, await waiting]
        return refused, done

    assert asyncio.run(run()) == ("yes", [1, 1])


def test_the_verifier_flags_each_kind_of_disagreement() -> None:
    checks = [
        verify.Check(0, "diagnostic", "A", "C", False, None),
        verify.Check(0, "practice", "3", "3", True, None),
        verify.Check(1, "diagnostic", "A", "", None, None),
        verify.Check(1, "practice", "3", "4", False, None),
    ]
    found = [f["code"] for f in verify.flags_of(checks, [M1, M2])]
    assert found == ["key_mismatch", "key_unverified", "practice_mismatch"]


@pytest.mark.parametrize("slip", sorted(matching.SLIPS))
def test_every_slip_pattern_is_a_valid_card_id(slip: str) -> None:
    assert slip.islower()
    assert 3 <= len(slip) <= 61


def test_card_layers_get_the_longer_model_timeout() -> None:
    from kshitij.layers.specs import SPECS

    assert {k: SPECS[k].timeout_seconds for k in ("L6", "L8", "L1B", "L5")} == {
        "L6": 150.0, "L8": 150.0, "L1B": 150.0, "L5": None,
    }  # fmt: skip


def test_l6_writes_with_prompt_v2_that_keeps_defaults_bare() -> None:
    """v0.44: hyperbola's defaults were sentences three runs running; v2 says a default is a
    bare value. The other layers stay on v1."""
    from kshitij.layers.specs import SPECS
    from kshitij.llm.prompts import load_prompt

    assert SPECS["L6"].prompt_version == "layer_l6/v2"
    assert SPECS["L8"].prompt_version == "layer_l8/v1"
    text = load_prompt("layer_l6", "v2").template
    assert "never a sentence" in text
    assert load_prompt("layer_l6", "v1").template != text
