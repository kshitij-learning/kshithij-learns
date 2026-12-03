"""The layout parser (B11): the five April 2026 papers' text layers parse to 75 = 60 + 15 with
four option ids per MCQ and numbers 1 to 75; the 2023 two-language layout is refused; every
structure check fires on a broken layout; and the real `pdftotext` reads a PDF the same way.
"""

import copy
import shutil

import pytest

from kshitij.papers import layout
from kshitij.papers.layout import LayoutError, Question
from tests.papers.pdfgen import SOURCES, fixture_pages, pdf

APRIL_2026 = {
    "JEE_APR26_4S2": ("B Tech 4th Apr 2026 Shift 2", "2026-04-04 Shift 2", 30),
    "JEE_APR26_5S1": ("B Tech 5th Apr 2026 Shift 1", "2026-04-05 Shift 1", 30),
    "JEE_APR26_5S2": ("B Tech 5th Apr 2026 Shift 2", "2026-04-05 Shift 2", 30),
    "JEE_APR26_6S1": ("B Tech 6th Apr 2026 Shift 1", "2026-04-06 Shift 1", 28),
    "JEE_APR26_6S2": ("B Tech 6th Apr 2026 Shift 2", "2026-04-06 Shift 2", 31),
}
needs_pdftotext = pytest.mark.skipif(
    shutil.which("pdftotext") is None, reason="poppler's pdftotext is not installed"
)


def parsed(name: str = "JEE_APR26_4S2") -> list[Question]:
    return layout.parse(fixture_pages(name))


@pytest.mark.parametrize("name", sorted(APRIL_2026))
def test_each_april_2026_paper_is_valid(name: str) -> None:
    pages = fixture_pages(name)
    name_on_page, session, page_count = APRIL_2026[name]
    head = layout.header(pages[0])
    questions = layout.parse(pages)

    assert len(pages) == page_count
    assert (head.paper_id, head.question_paper_name, head.session) == (
        name,
        name_on_page,
        session,
    )
    assert (head.exam_type, head.year) == ("jee_mains", 2026)
    assert layout.check(questions) == []
    assert len(questions) == 75
    assert [q.number for q in questions] == list(range(1, 76))
    for subject in layout.SUBJECTS:
        mine = [q for q in questions if q.subject == subject]
        assert [(q.section, q.question_type) for q in mine] == [("Section A", "MCQ")] * 20 + [
            ("Section B", "SA")
        ] * 5
    assert all(len(q.option_ids) == 4 for q in questions if q.question_type == "MCQ")
    assert all(q.option_ids == [] for q in questions if q.question_type == "SA")
    assert questions[0].page == 1


def test_question_one_of_4_april_shift_2() -> None:
    first = parsed()[0]
    assert first == Question(
        position=1,
        number=1,
        source_question_id="695278376",
        question_type="MCQ",
        subject="Mathematics",
        section="Section A",
        page=1,
        option_ids=["6952781276", "6952781277", "6952781278", "6952781279"],
    )


def test_the_2023_layout_is_refused_and_why() -> None:
    pages = fixture_pages("JEE_2023_SET141")
    with pytest.raises(LayoutError) as refused:
        layout.header(pages[0])
    assert refused.value.code == "unsupported_layout"
    assert "'141'" in refused.value.message
    # What the reference parser reported for it: every question printed twice.
    codes = {i.code for i in layout.check(layout.parse(pages))}
    assert {"count", "numbering", "duplicate_question_id"} <= codes


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("Subject Name : B. Arch", "no 'Question Paper Name'"),
        ("Question Paper Name : B Arch 4th Apr 2026 Shift 1\nSubject Name : B. Arch", "not B.E."),
    ],
)
def test_header_refuses_what_it_cannot_place(line: str, message: str) -> None:
    with pytest.raises(LayoutError, match=message):
        layout.header(line)


def test_header_reads_other_dates() -> None:
    head = layout.header("Question Paper Name : B E B Tech 1st February 2027 Shift-1\n")
    assert (head.paper_id, head.session, head.year) == ("JEE_FEB27_1S1", "2027-02-01 Shift 1", 2027)


def test_split_pages_drops_the_final_form_feed() -> None:
    assert layout.split_pages("one\ftwo\f") == ["one", "two"]
    assert layout.split_pages("") == []


def codes(questions: list[Question]) -> list[str]:
    return [i.code for i in layout.check(questions)]


def test_a_missing_option_id_is_named() -> None:
    questions = parsed()
    questions[4].option_ids.pop()
    issues = layout.check(questions)
    assert [(i.code, i.message) for i in issues] == [
        ("options", "question 5 (id 695278380) has 3 option ids, expected 4")
    ]


def test_every_structure_check_fires() -> None:
    base = parsed()

    dropped = copy.deepcopy(base)
    del dropped[74]
    assert codes(dropped) == ["count", "subject_split"]

    renumbered = copy.deepcopy(base)
    renumbered[9].number = 11
    assert codes(renumbered) == ["numbering"]

    repeated = copy.deepcopy(base)
    repeated[1].source_question_id = repeated[0].source_question_id
    assert codes(repeated) == ["duplicate_question_id"]

    shared_option = copy.deepcopy(base)
    shared_option[1].option_ids[0] = shared_option[0].option_ids[0]
    assert codes(shared_option) == ["duplicate_option_id"]

    orphan = copy.deepcopy(base)
    orphan[0].subject = orphan[0].section = None
    assert codes(orphan) == ["section", "subject_split"]

    swapped = copy.deepcopy(base)
    swapped[0].question_type = "SA"
    swapped[0].option_ids = []
    assert codes(swapped) == ["section_type", "subject_split"]


def test_extract_refuses_what_is_not_a_pdf() -> None:
    with pytest.raises(LayoutError) as refused:
        layout.extract(b"PK\x03\x04 a zip")
    assert refused.value.code == "not_pdf"


@needs_pdftotext
def test_pdftotext_reads_the_same_layout_from_a_pdf() -> None:
    pages = layout.extract(pdf(fixture_pages("JEE_APR26_4S2")))
    assert len(pages) == 30
    assert layout.header(pages[0]).paper_id == "JEE_APR26_4S2"
    assert layout.parse(pages) == parsed()


@needs_pdftotext
def test_a_broken_pdf_is_unreadable() -> None:
    with pytest.raises(LayoutError) as refused:
        layout.extract(b"%PDF-1.4\nthis is not a PDF body")
    assert refused.value.code == "unreadable_pdf"


@needs_pdftotext
@pytest.mark.skipif(not SOURCES.is_dir(), reason="the real papers are not in sources/nta")
@pytest.mark.parametrize("name", sorted(APRIL_2026))
def test_the_real_pdfs_match_their_text_layers(name: str) -> None:
    day, shift = name[-3], name[-1]
    suffix = {"4": "4th", "5": "5th", "6": "6th"}[day]
    real = SOURCES / f"jeemains-{suffix}_april26_shift{shift}.pdf"
    pages = layout.extract(real.read_bytes())
    assert layout.parse(pages) == parsed(name)
    assert layout.check(layout.parse(pages)) == []
