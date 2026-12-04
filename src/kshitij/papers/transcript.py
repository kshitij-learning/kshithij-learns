"""What a transcription must look like (doc 05 §6.2, S3; B12).

`Transcript` is the model's output for one chunk of a subject's questions; the rules check
it against the questions the layout parser expects (count, order, options) and against
doc 05's S3 list (LaTeX balance, no metadata lines, `[illegible]` only when uncertain). A
diagram box the model gets wrong is not a rule: the question keeps its page image and is
flagged instead (B12 decision 5).

`SubjectDraft` is what faculty review: a subject's questions with their NTA ids, checked
by the same text rules, so an edit cannot approve what the model could not.
"""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from kshitij.build.contract import Violation
from kshitij.papers.layout import Question

ILLEGIBLE = "[illegible]"
METADATA = re.compile(r"Question\s+(Number|Id)\s*:|^\s*Options\s*:", re.IGNORECASE | re.MULTILINE)
MAX_DIAGRAMS = 4
OPTIONS = 4
LABELS = "ABCD"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DiagramIn(_Strict):
    page: int = Field(description="the paper's page number the diagram is printed on")
    box: list[int] = Field(
        min_length=4, max_length=4, description="[ymin, xmin, ymax, xmax] on 0..1000"
    )


class QuestionIn(_Strict):
    question_number: int
    question_text: str
    options: list[str]
    has_diagram: bool
    diagram_note: str = ""
    diagrams: list[DiagramIn] = Field(default_factory=list, max_length=MAX_DIAGRAMS)
    uncertain: bool


class Transcript(_Strict):
    """The model's output for one chunk."""

    questions: list[QuestionIn] = Field(min_length=1, max_length=25)


class OptionOut(_Strict):
    label: Literal["A", "B", "C", "D"]
    source_option_id: str = Field(min_length=1)
    text: str


class DiagramOut(_Strict):
    page: int = Field(gt=0)
    box: list[int] = Field(min_length=4, max_length=4)
    uri: str = Field(min_length=1)


class QuestionOut(_Strict):
    number: int = Field(gt=0)
    source_question_id: str = Field(min_length=1)
    question_type: Literal["MCQ", "SA"]
    section: str
    page: int = Field(gt=0)
    question_text: str
    options: list[OptionOut]
    has_diagram: bool
    diagram_note: str = ""
    diagrams: list[DiagramOut] = Field(default_factory=list)
    uncertain: bool


class SubjectDraft(_Strict):
    """One subject of one paper as faculty review it (review kind `paper_subject`)."""

    paper_id: str = Field(min_length=1)
    subject: str = Field(min_length=1)
    first_page: int = Field(gt=0)
    last_page: int = Field(gt=0)
    questions: list[QuestionOut] = Field(min_length=1, max_length=25)


# --- chunks -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Chunk:
    """Some of a subject's questions and the pages they are printed on: from the first one's
    page to the page the next question in the paper starts on, since a question's options can
    run onto that page."""

    label: str
    questions: tuple[Question, ...]
    first_page: int
    last_page: int

    @property
    def numbers(self) -> list[int]:
        return [q.number for q in self.questions]


def chunk(label: str, questions: list[Question], paper: list[Question], pages: int) -> Chunk:
    later = [q for q in paper if q.position > questions[-1].position]
    last = later[0].page if later else pages
    return Chunk(label, tuple(questions), questions[0].page, max(last, questions[-1].page))


def smaller(c: Chunk, paper: list[Question], pages: int) -> list[Chunk]:
    """The chunk-shrink retry (doc 05 S3): a whole subject splits into its sections; a section
    (or a part) into halves; a single question cannot shrink."""
    qs = list(c.questions)
    sections = list(dict.fromkeys(q.section for q in qs))
    if len(sections) > 1:
        return [
            chunk(str(s), [q for q in qs if q.section == s], paper, pages)
            for s in sections
            if s is not None
        ]
    if len(qs) < 2:
        return []
    half = len(qs) // 2
    return [
        chunk(f"{c.label} 1/2", qs[:half], paper, pages),
        chunk(f"{c.label} 2/2", qs[half:], paper, pages),
    ]


def expected_list(questions: Iterable[Question]) -> str:
    """Doc 05 §6.1's expected list: "51 MCQ 4 options; 52 MCQ 4 options; ... 71 numeric"."""
    return "; ".join(
        f"{q.number} MCQ {len(q.option_ids)} options"
        if q.question_type == "MCQ"
        else f"{q.number} numeric"
        for q in questions
    )


# --- rules ------------------------------------------------------------------------------------

Rule = Callable[[dict[str, Any]], list[Violation]]


def unbalanced(text: str) -> str | None:
    """Why the LaTeX in `text` is unbalanced, or None: `$` delimiters pair up (an escaped
    `\\$` is a dollar sign) and braces close in order."""
    plain = text.replace("\\$", "").replace("\\{", "").replace("\\}", "")
    if plain.count("$") % 2:
        return "an odd number of $ delimiters"
    depth = 0
    for ch in plain:
        depth += {"{": 1, "}": -1}.get(ch, 0)
        if depth < 0:
            return "a } with no {"
    return "a { that is never closed" if depth else None


def text_rules(where: str, text: str, options: list[str], uncertain: bool) -> list[Violation]:
    out = []
    if not text.strip():
        out.append(Violation("empty", f"{where}.question_text", "the question text is empty"))
    for name, value in [
        ("question_text", text),
        *((f"options[{i}]", o) for i, o in enumerate(options)),
    ]:
        field = f"{where}.{name}"
        if METADATA.search(value):
            out.append(
                Violation(
                    "metadata",
                    field,
                    "it copies a 'Question Number', 'Question Id' or 'Options' line",
                )
            )
        reason = unbalanced(value)
        if reason:
            out.append(Violation("latex", field, f"the LaTeX has {reason}"))
        if ILLEGIBLE in value and not uncertain:
            out.append(
                Violation("illegible", field, f"{ILLEGIBLE} is written but uncertain is false")
            )
    return out


def option_rules(where: str, kind: str, count: int, options: list[str]) -> list[Violation]:
    if kind == "MCQ":
        if len(options) != count:
            return [
                Violation(
                    "options",
                    f"{where}.options",
                    f"an MCQ needs {count} options, got {len(options)}",
                )
            ]
        return [
            Violation("empty", f"{where}.options[{i}]", "the option is empty")
            for i, o in enumerate(options)
            if not o.strip()
        ]
    if options:
        return [Violation("options", f"{where}.options", "a numeric question has no options")]
    return []


def transcript_rules(c: Chunk) -> tuple[Rule, ...]:
    """The model's output for chunk `c`: exactly the expected questions, in order, each
    passing the option and text rules."""
    expected = {q.number: q for q in c.questions}

    def numbers(data: dict[str, Any]) -> list[Violation]:
        got = [q["question_number"] for q in data["questions"]]
        if got == c.numbers:
            return []
        missing = [n for n in c.numbers if n not in got]
        extra = sorted({n for n in got if n not in expected or got.count(n) > 1})
        parts = [f"expected questions {c.numbers}, in that order"]
        if missing:
            parts.append(f"missing {missing}")
        if extra:
            parts.append(f"unexpected or repeated {extra}")
        return [Violation("expected", "questions", "; ".join(parts))]

    def each(data: dict[str, Any]) -> list[Violation]:
        out = []
        for q in data["questions"]:
            layout = expected.get(q["question_number"])
            if layout is None:
                continue
            where = f"questions[{q['question_number']}]"
            out += option_rules(where, layout.question_type, len(layout.option_ids), q["options"])
            out += text_rules(where, q["question_text"], q["options"], q["uncertain"])
        return out

    return (numbers, each)


def draft_rules(data: dict[str, Any]) -> list[Violation]:
    """A subject draft as faculty leave it: numbers unique, A-D options with ids on an MCQ,
    none on a numeric question, and the text rules."""
    out = []
    numbers = [q["number"] for q in data["questions"]]
    if len(set(numbers)) != len(numbers):
        out.append(Violation("expected", "questions", "a question number appears twice"))
    for q in data["questions"]:
        where = f"questions[{q['number']}]"
        texts = [o["text"] for o in q["options"]]
        out += option_rules(where, q["question_type"], OPTIONS, texts)
        labels = [o["label"] for o in q["options"]]
        if q["question_type"] == "MCQ" and labels != list(LABELS[: len(labels)]):
            out.append(
                Violation("options", f"{where}.options", "options are labelled A to D in order")
            )
        out += text_rules(where, q["question_text"], texts, q["uncertain"])
    return out
