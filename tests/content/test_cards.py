"""The card contract (B29): each type validates, the wrong shape is refused, LaTeX must
balance, and the fixture file builds a valid card for every wrong answer."""

import copy
from typing import Any

import pytest
from pydantic import ValidationError

from kshitij.content import fixture
from kshitij.content.cards import (
    ConceptFallbackCard,
    ExecutionSlipCard,
    MisconceptionCard,
    balanced_latex,
    garbled,
    parse_card,
)

PROVENANCE = {
    "content_version": "fixture-x",
    "fixture": True,
    "misconception_id": "FIX.MIS.A",
    "distractor_template_id": None,
    "approved_by": "fixture, checked",
    "approved_at": None,
}
PROBE: dict[str, Any] = {
    "probe_id": 1,
    "misconception_id": "FIX.MIS.A",
    "prompt": r"If $\log_{0.5} t \ge 0$, which is true?",
    "options": [{"label": "A", "text": r"$t \ge 1$"}, {"label": "B", "text": r"$0 < t \le 1$"}],
    "correct_label": "B",
}
MISCONCEPTION: dict[str, Any] = {
    "card_type": "misconception",
    "concept_id": "FIX.MAT.FUNC.DOMAIN",
    "concept_name": "Domain of a function",
    "misconception_id": "FIX.MIS.A",
    "what_you_calculated": r"You solved $x - 1 \ge 1$.",
    "why_it_felt_right": "It works for base 10.",
    "root_belief": "The inequality keeps its direction.",
    "how_to_fix": "Check the base first.",
    "prereq_hints": [{"concept_id": "FIX.MAT.LOG", "name": "Logs", "why": "Monotonicity."}],
    "probe": PROBE,
    "provenance": PROVENANCE,
}
SLIP: dict[str, Any] = {
    "card_type": "execution_slip",
    "concept_id": "FIX.MAT.FUNC.DOMAIN",
    "concept_name": "Domain of a function",
    "slip_pattern": {"pattern_id": "sign_slip", "name": "Sign slip"},
    "what_happened": r"You solved $x - 1 = 0$ as $x = -1$.",
    "correct_step": r"$x = 1$.",
    "provenance": {**PROVENANCE, "misconception_id": None},
}
FALLBACK: dict[str, Any] = {
    "card_type": "concept_fallback",
    "concept_id": "FIX.MAT.FUNC.DOMAIN",
    "concept_name": "Domain of a function",
    "reason": "numeric",
    "solution_path": ["Step one.", "Step two."],
    "top_misconceptions": [{"misconception_id": "FIX.MIS.A", "statement": "A belief."}],
    "prereq_hints": [],
    "probe": None,
    "provenance": {**PROVENANCE, "misconception_id": None},
}


def test_each_card_type_validates_to_its_model() -> None:
    assert isinstance(parse_card(MISCONCEPTION), MisconceptionCard)
    assert isinstance(parse_card(SLIP), ExecutionSlipCard)
    card = parse_card(FALLBACK)
    assert isinstance(card, ConceptFallbackCard)
    assert parse_card(card.model_dump_json()) == card  # survives the database round trip


def changed(base: dict[str, Any], path: str, value: Any) -> dict[str, Any]:
    data = copy.deepcopy(base)
    *parents, last = path.split(".")
    target = data
    for key in parents:
        target = target[key]
    if value is ...:
        del target[last]
    else:
        target[last] = value
    return data


@pytest.mark.parametrize(
    ("base", "path", "value"),
    [
        (MISCONCEPTION, "card_type", "belief"),  # unknown type
        (MISCONCEPTION, "probe", ...),  # a misconception card needs a probe
        (MISCONCEPTION, "extra", "x"),  # unknown fields are refused
        (MISCONCEPTION, "prereq_hints", MISCONCEPTION["prereq_hints"] * 3),  # at most 2
        (MISCONCEPTION, "provenance.misconception_id", "FIX.MIS.B"),  # names differ
        (MISCONCEPTION, "probe.misconception_id", "FIX.MIS.B"),
        (MISCONCEPTION, "probe.correct_label", "C"),  # the key is not an option
        (MISCONCEPTION, "probe.options", [PROBE["options"][0]] * 2),  # repeated labels
        (MISCONCEPTION, "what_you_calculated", r"You solved $x \ge 1."),  # open $
        (SLIP, "slip_pattern", ...),
        (SLIP, "what_happened", " padded"),
        (FALLBACK, "reason", "guess"),
        (FALLBACK, "solution_path", []),
        (FALLBACK, "top_misconceptions", FALLBACK["top_misconceptions"] * 4),  # at most 3
        (FALLBACK, "concept_id", "fix.lowercase"),
    ],
)
def test_the_wrong_shape_is_refused(base: dict[str, Any], path: str, value: Any) -> None:
    with pytest.raises(ValidationError):
        parse_card(changed(base, path, value))


@pytest.mark.parametrize(
    "text",
    [
        r"$x$ and $$y$$",
        r"Costs \$5 and $x > 0$",
        r"\(\frac{1}{2}\) and \[x\]",
        r"$\mathbb{R} \setminus \{1\}$",
        r"$\left(\frac{3}{2}, 2\right]$",
    ],
)
def test_balanced_latex_passes(text: str) -> None:
    assert balanced_latex(text) == text


@pytest.mark.parametrize(
    ("text", "error"),
    [
        (r"$x", "unbalanced \\$"),
        (r"$$x$", "unbalanced \\$"),
        (r"\(x", r"unbalanced \\\("),
        (r"\(\(x\)\)", r"unbalanced \\\("),
        (r"x\]", r"unbalanced \\\["),
        (r"$\frac{1}{2$", "unbalanced braces"),
        (r"$x}$", "unbalanced braces"),
        ("", "non-empty"),
    ],
)
def test_unbalanced_latex_is_refused(text: str, error: str) -> None:
    with pytest.raises(ValueError, match=error):
        balanced_latex(text)


def test_a_command_that_lost_its_backslash_is_found() -> None:
    """Seen in real matches (25 Dec 2026): JSON read the `\\t` of `\\times` as a tab."""
    fine = {
        "a": r"$2 \times 3 \neq \frac{1}{2}$",
        "b": ["Line one.\n\nu = 3 and\ne is odd"],
        "c": 1,
    }
    assert garbled(fine) == []
    broken = {"a": "$2 \times 3$", "b": [r"$\sqrt{2}$", "$\frac{1}{2}$"], "c": "$x \neq 1$"}
    assert garbled(broken) == ["a", "b[1]", "c"]
    # a published card is still read: only a match under review and a compile refuse it
    assert balanced_latex(broken["a"]) == broken["a"]  # type: ignore[arg-type]


def test_the_fixture_builds_a_valid_card_for_every_wrong_answer() -> None:
    cards = fixture.check(fixture.read_spec())

    types = [c.card.card_type for c in cards]
    assert len(cards) == 26  # 8 questions x 3 wrong options, and 2 numeric questions
    assert (types.count("misconception"), types.count("execution_slip")) == (10, 9)
    fallbacks = [c.card for c in cards if isinstance(c.card, ConceptFallbackCard)]
    assert sorted(c.reason for c in fallbacks) == ["numeric"] * 2 + ["unmapped_option"] * 5
    assert all(c.card.provenance.fixture for c in cards)
    assert all(c.card.concept_id.startswith("FIX.") for c in cards)


@pytest.mark.parametrize(
    ("question", "change", "error"),
    [
        (0, {"correct_answer": "B"}, "one correct key"),
        (0, {"options": []}, "one correct key"),
        (8, {"options": [{"label": "A", "text": "x", "correct": True}]}, "no options"),
    ],
)
def test_a_malformed_fixture_is_refused(question: int, change: dict[str, Any], error: str) -> None:
    spec = fixture.read_spec()
    spec.questions[question] = spec.questions[question].model_copy(
        update={
            k: [fixture.OptionSpec(**o) for o in v] if k == "options" else v
            for k, v in change.items()
        }
    )
    with pytest.raises(ValueError, match=error):
        fixture.check(spec)


def test_a_wrong_option_without_a_diagnosis_is_refused() -> None:
    spec = fixture.read_spec()
    q = spec.questions[0]
    options = [o.model_copy(update={"diagnosis": None}) if o.label == "B" else o for o in q.options]
    spec.questions[0] = q.model_copy(update={"options": options})
    with pytest.raises(ValueError, match="needs a diagnosis"):
        fixture.check(spec)


def test_the_fixture_spreads_its_answer_keys() -> None:
    spec = fixture.read_spec()
    keys = [q.correct_answer for q in spec.questions if q.type == "MCQ"]

    assert sorted(keys) == ["A", "A", "B", "B", "C", "C", "D", "D"]
    assert sorted(p.correct_label for p in spec.probes) == ["A", "B", "C", "D"]
    assert spec.version.version_id == "fixture-functions-domain-v2"


def test_keys_all_on_one_letter_are_refused() -> None:
    with pytest.raises(ValueError, match="every question answer key is A"):
        fixture.spread("question", ["A"] * 8)
    with pytest.raises(ValueError, match="every probe answer key is B"):
        fixture.spread("probe", ["B"] * 4)
    fixture.spread("question", ["A"])  # a single question has nothing to spread
    fixture.spread("probe", ["A", "B"])


def test_the_review_sheet_lists_every_question_and_card() -> None:
    text = "\n".join(fixture.sheet(fixture.read_spec()))

    assert text.count("### FIX_Q") == 10
    assert text.count("- **Card for") == 26
    assert "## Misconceptions" in text
    assert "→ **B**" in text  # probe keys are shown
