"""B12's checks on a transcription, without a database: the expected-question rule, options,
doc 05 S3's text rules (LaTeX balance, metadata lines, `[illegible]` only when uncertain),
the review draft's rules, and how a subject's pages and the chunk-shrink retry are worked out
from the real 4 April Shift 2 layout."""

from typing import Any

import pytest

from kshitij.papers import layout
from kshitij.papers.transcript import (
    chunk,
    draft_rules,
    expected_list,
    smaller,
    transcript_rules,
    unbalanced,
)
from tests.papers.pdfgen import fixture_pages

PAPER = layout.parse(fixture_pages("JEE_APR26_4S2"))
PAGES = 30


def subject(name: str) -> list[layout.Question]:
    return [q for q in PAPER if q.subject == name]


def entry(n: int, options: int = 4, **over: Any) -> dict[str, Any]:
    base = {
        "question_number": n,
        "question_text": f"Find $x$ if $x^{{2}} = {n}$.",
        "options": [f"${i}$" for i in range(options)],
        "has_diagram": False,
        "diagram_note": "",
        "diagrams": [],
        "uncertain": False,
    }
    return base | over


def check(c: Any, questions: list[dict[str, Any]]) -> list[str]:
    data = {"questions": questions}
    return [v.text() for rule in transcript_rules(c) for v in rule(data)]


def test_a_subject_runs_from_its_first_page_to_where_the_next_subject_starts() -> None:
    physics = chunk("all", subject("Physics"), PAPER, PAGES)
    assert (physics.first_page, physics.last_page) == (10, 19)
    assert physics.numbers == list(range(26, 51))
    chemistry = chunk("all", subject("Chemistry"), PAPER, PAGES)
    assert (chemistry.first_page, chemistry.last_page) == (19, 30)  # the paper's last page


def test_a_chunk_shrinks_to_sections_then_halves_then_stops() -> None:
    whole = chunk("all", subject("Physics"), PAPER, PAGES)
    sections = smaller(whole, PAPER, PAGES)
    assert [(c.label, len(c.questions), c.first_page, c.last_page) for c in sections] == [
        ("Section A", 20, 10, 17),  # Q46, Section B's first, starts on page 17
        ("Section B", 5, 17, 19),
    ]
    halves = smaller(sections[0], PAPER, PAGES)
    assert [(c.label, c.numbers[0], c.numbers[-1]) for c in halves] == [
        ("Section A 1/2", 26, 35),
        ("Section A 2/2", 36, 45),
    ]
    one = chunk("x", subject("Physics")[:1], PAPER, PAGES)
    assert smaller(one, PAPER, PAGES) == []


def test_the_expected_list_names_each_question_and_its_options() -> None:
    sec_b = smaller(chunk("all", subject("Mathematics"), PAPER, PAGES), PAPER, PAGES)[1]
    assert (
        expected_list(sec_b.questions)
        == "21 numeric; 22 numeric; 23 numeric; 24 numeric; 25 numeric"
    )
    assert expected_list(subject("Mathematics")[:2]) == "1 MCQ 4 options; 2 MCQ 4 options"


def test_a_clean_transcript_passes() -> None:
    c = chunk("all", subject("Mathematics"), PAPER, PAGES)
    good = [entry(n) if n <= 20 else entry(n, options=0) for n in range(1, 26)]
    assert check(c, good) == []


def test_missing_extra_and_reordered_questions_are_named() -> None:
    c = chunk("x", subject("Mathematics")[:3], PAPER, PAGES)
    assert check(c, [entry(1), entry(3)]) == [
        "questions: expected questions [1, 2, 3], in that order; missing [2] (expected)"
    ]
    assert check(c, [entry(1), entry(2), entry(3), entry(9)]) == [
        "questions: expected questions [1, 2, 3], in that order; unexpected or repeated [9] (expected)"  # noqa: E501
    ]
    assert "in that order" in check(c, [entry(2), entry(1), entry(3)])[0]


def test_option_counts_follow_the_layout() -> None:
    c = chunk("x", [subject("Mathematics")[0], subject("Mathematics")[20]], PAPER, PAGES)
    found = check(c, [entry(1, options=3), entry(21, options=1)])
    assert found == [
        "questions[1].options: an MCQ needs 4 options, got 3 (options)",
        "questions[21].options: a numeric question has no options (options)",
    ]
    assert check(c, [entry(1, options=4) | {"options": ["a", " ", "c", "d"]}, entry(21, 0)]) == [
        "questions[1].options[1]: the option is empty (empty)"
    ]


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("$x$ and $y$", None),
        ("costs \\$5 and $x^{2}$", None),
        ("a set \\{1, 2\\} with $\\frac{a}{b}$", None),
        ("$x", "an odd number of $ delimiters"),
        ("$\\frac{a}{b$", "a { that is never closed"),
        ("$x}$", "a } with no {"),
    ],
)
def test_latex_balance(text: str, reason: str | None) -> None:
    assert unbalanced(text) == reason


def test_text_rules_catch_metadata_empty_text_and_unflagged_illegible() -> None:
    c = chunk("x", subject("Mathematics")[:1], PAPER, PAGES)
    found = check(
        c,
        [
            entry(1)
            | {
                "question_text": "Question Number : 1 Question Id : 695278376 What is $x$?",
                "options": ["1", "2", "[illegible]", "Options : 4"],
            }
        ],
    )
    assert found == [
        "questions[1].question_text: it copies a 'Question Number', 'Question Id' or 'Options' line (metadata)",  # noqa: E501
        "questions[1].options[2]: [illegible] is written but uncertain is false (illegible)",
        "questions[1].options[3]: it copies a 'Question Number', 'Question Id' or 'Options' line (metadata)",  # noqa: E501
    ]
    assert check(c, [entry(1) | {"question_text": "  "}]) == [
        "questions[1].question_text: the question text is empty (empty)"
    ]
    assert check(c, [entry(1) | {"question_text": "Find [illegible]", "uncertain": True}]) == []


def draft_question(n: int, kind: str = "MCQ", **over: Any) -> dict[str, Any]:
    options = [
        {"label": lab, "source_option_id": f"o{n}{lab}", "text": f"${lab}$"} for lab in "ABCD"
    ]
    return {
        "number": n,
        "source_question_id": f"q{n}",
        "question_type": kind,
        "section": "Section A",
        "page": 1,
        "question_text": "Find $x$.",
        "options": options if kind == "MCQ" else [],
        "has_diagram": False,
        "diagram_note": "",
        "diagrams": [],
        "uncertain": False,
    } | over


def test_the_review_draft_rules() -> None:
    def errors(*questions: dict[str, Any]) -> list[str]:
        return [v.text() for v in draft_rules({"questions": list(questions)})]

    assert errors(draft_question(1), draft_question(21, "SA")) == []
    assert errors(draft_question(1), draft_question(1)) == [
        "questions: a question number appears twice (expected)"
    ]
    swapped = draft_question(1)
    swapped["options"][0]["label"], swapped["options"][1]["label"] = "B", "A"
    assert errors(swapped) == [
        "questions[1].options: options are labelled A to D in order (options)"
    ]
    assert errors(draft_question(2, question_text="$x")) == [
        "questions[2].question_text: the LaTeX has an odd number of $ delimiters (latex)"
    ]
