"""The NTA paper layout, read from the PDF's text layer only (B11; reference `nta_layout.py`).

An NTA JEE Main question paper is a hybrid PDF: the questions and options are images, while
the text layer carries the metadata, namely each question's number, NTA question id and type,
the subject and section it sits in, and each MCQ's NTA option ids. This module reads that
layer and nothing else. No model is called; B12 transcribes the images.

`extract` runs poppler's `pdftotext -layout`, as the reference parser does, and splits the
output into pages. `header` reads the exam, date and shift from page 1. `parse` is the
reference parser's loop over pages and lines, and `check` is the structure validation.
"""

import re
import subprocess
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

QUESTION_RE = re.compile(
    r"Question Number\s*:\s*(\d+)\s+Question Id\s*:\s*(\d+)\s+Question Type\s*:\s*(MCQ|SA)"
)
SECTION_RE = re.compile(r"^\s*(Mathematics|Physics|Chemistry)\s+Section\s+([AB])\s*$")
OPTION_RE = re.compile(r"^\s*(\d{6,})\.\s*$")
NAME_RE = re.compile(r"^\s*Question Paper Name\s*:\s*(.+?)\s*$", re.M)
SUBJECT_NAME_RE = re.compile(r"^\s*Subject Name\s*:\s*(.+?)\s*$", re.M)
SHIFT_RE = re.compile(
    r"(\d{1,2})(?:st|nd|rd|th)?\s+"
    r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+"
    r"(\d{4})\s+Shift\s*[-:]?\s*(\d)",
    re.I,
)
B_TECH_RE = re.compile(r"\bB\.?\s*(Tech|E)\b", re.I)
MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
MAX_OPTIONS = 6  # the reference parser's cap: it never reads more than six option ids
SUBJECTS = ("Mathematics", "Physics", "Chemistry")
# The JEE Main paper 1 pattern since 2024: per subject, 20 MCQs in Section A and 5 numeric
# (SA) questions in Section B, all compulsory; 75 in all, 4 options per MCQ.
PER_SUBJECT = {("Section A", "MCQ"): 20, ("Section B", "SA"): 5}
TOTAL = 75
OPTIONS_PER_MCQ = 4
EXTRACT_TIMEOUT_S = 60


class LayoutError(Exception):
    """The PDF cannot be read as an NTA paper: not a PDF, or a layout this parser refuses."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Header:
    question_paper_name: str
    exam_type: str
    year: int
    session: str  # e.g. "2026-04-04 Shift 2", unique per exam and year (0001)
    paper_id: str  # e.g. "JEE_APR26_4S2", the form 0001 documents


@dataclass
class Question:
    position: int  # order read from the PDF, from 1
    number: int
    source_question_id: str
    question_type: Literal["MCQ", "SA"]
    subject: str | None
    section: str | None
    page: int
    option_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Issue:
    code: str
    message: str


def extract(pdf: bytes) -> list[str]:
    """The text layer, one string per page, as `pdftotext -layout` lays it out."""
    if not pdf.startswith(b"%PDF-"):
        raise LayoutError("not_pdf", "the file is not a PDF")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "paper.pdf"
        path.write_bytes(pdf)
        try:
            done = subprocess.run(  # noqa: S603  # fixed argv; the file is ours
                ["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"],  # noqa: S607
                capture_output=True,
                timeout=EXTRACT_TIMEOUT_S,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise LayoutError("unreadable_pdf", "reading the PDF's text took too long") from exc
    if done.returncode != 0:
        detail = done.stderr.decode(errors="replace").strip().splitlines()[-1:] or ["no detail"]
        raise LayoutError("unreadable_pdf", f"the PDF's text layer cannot be read: {detail[0]}")
    return split_pages(done.stdout.decode("utf-8", errors="replace"))


def split_pages(text: str) -> list[str]:
    """pdftotext ends every page with a form feed, so the last piece is empty."""
    pages = text.split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    return pages


def header(page_one: str) -> Header:
    """The exam, date and shift that page 1 names; refuses a layout it cannot place."""
    name_match = NAME_RE.search(page_one)
    if name_match is None:
        raise LayoutError(
            "unsupported_layout", "page 1 has no 'Question Paper Name'; this is not an NTA paper"
        )
    name = name_match.group(1)
    subject_match = SUBJECT_NAME_RE.search(page_one)
    subject_name = subject_match.group(1) if subject_match else ""
    if not (B_TECH_RE.search(name) or B_TECH_RE.search(subject_name)):
        raise LayoutError(
            "unsupported_layout",
            f"the paper {name!r} is not B.E./B.Tech (JEE Main paper 1); only paper 1 is read",
        )
    shift = SHIFT_RE.search(name)
    if shift is None:
        raise LayoutError(
            "unsupported_layout",
            f"page 1 names the paper {name!r}, with no date and shift. Only the single-language "
            "layout of the 2026 papers is read; older layouts are a decision for B16.",
        )
    day, month, year, number = (
        int(shift.group(1)),
        MONTHS.index(shift.group(2).upper()[:3]) + 1,
        int(shift.group(3)),
        int(shift.group(4)),
    )
    return Header(
        question_paper_name=name,
        exam_type="jee_mains",
        year=year,
        session=f"{year:04d}-{month:02d}-{day:02d} Shift {number}",
        paper_id=f"JEE_{MONTHS[month - 1]}{year % 100:02d}_{day}S{number}",
    )


def parse(pages: list[str]) -> list[Question]:
    """The reference parser: a section heading sets the subject and section; a question line
    starts a question; option-id lines that follow belong to the current MCQ."""
    subject: str | None = None
    section: str | None = None
    questions: list[Question] = []
    current: Question | None = None
    for page_number, page in enumerate(pages, start=1):
        for line in page.splitlines():
            heading = SECTION_RE.match(line)
            if heading:
                subject, section = heading.group(1), "Section " + heading.group(2)
                current = None
                continue
            found = QUESTION_RE.search(line)
            if found:
                kind: Literal["MCQ", "SA"] = "MCQ" if found.group(3) == "MCQ" else "SA"
                current = Question(
                    position=len(questions) + 1,
                    number=int(found.group(1)),
                    source_question_id=found.group(2),
                    question_type=kind,
                    subject=subject,
                    section=section,
                    page=page_number,
                )
                questions.append(current)
                continue
            if current is not None and current.question_type == "MCQ":
                option = OPTION_RE.match(line)
                if option and len(current.option_ids) < MAX_OPTIONS:
                    current.option_ids.append(option.group(1))
    return questions


def check(questions: list[Question]) -> list[Issue]:
    """Structure validation. An empty list means the paper is valid."""
    issues: list[Issue] = []
    if len(questions) != TOTAL:
        issues.append(Issue("count", f"{len(questions)} questions, expected {TOTAL}"))
    numbers = [q.number for q in questions]
    if numbers != list(range(1, len(numbers) + 1)):
        first = next((i for i, n in enumerate(numbers, start=1) if n != i), len(numbers) + 1)
        issues.append(
            Issue(
                "numbering",
                f"question numbers do not run 1 to {len(numbers)} in order: question "
                f"{first} in the file is numbered {numbers[first - 1]}",
            )
        )
    repeated = sorted(
        k for k, n in Counter(q.source_question_id for q in questions).items() if n > 1
    )
    if repeated:
        issues.append(
            Issue(
                "duplicate_question_id",
                f"{len(repeated)} NTA question ids appear more than once, e.g. {repeated[0]}",
            )
        )
    options = Counter(o for q in questions for o in q.option_ids)
    repeated_options = sorted(k for k, n in options.items() if n > 1)
    if repeated_options:
        issues.append(
            Issue(
                "duplicate_option_id",
                f"{len(repeated_options)} NTA option ids appear more than once, "
                f"e.g. {repeated_options[0]}",
            )
        )
    for q in questions:
        label = f"question {q.number} (id {q.source_question_id})"
        if q.subject is None or q.section is None:
            issues.append(Issue("section", f"{label} comes before any subject section"))
        if q.question_type == "MCQ" and len(q.option_ids) != OPTIONS_PER_MCQ:
            issues.append(
                Issue(
                    "options",
                    f"{label} has {len(q.option_ids)} option ids, expected {OPTIONS_PER_MCQ}",
                )
            )
        expected = {"Section A": "MCQ", "Section B": "SA"}.get(q.section or "")
        if expected and q.question_type != expected:
            issues.append(
                Issue(
                    "section_type",
                    f"{label} is {q.question_type} in {q.section}, expected {expected}",
                )
            )
    split: Counter[tuple[str | None, str | None, str]] = Counter(
        (q.subject, q.section, q.question_type) for q in questions
    )
    for subject in SUBJECTS:
        for (section, kind), expected_count in PER_SUBJECT.items():
            found_count = split.get((subject, section, kind), 0)
            if found_count != expected_count:
                issues.append(
                    Issue(
                        "subject_split",
                        f"{subject} {section}: {found_count} {kind} questions, "
                        f"expected {expected_count}",
                    )
                )
    return issues
