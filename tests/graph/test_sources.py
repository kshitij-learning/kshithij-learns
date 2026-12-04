"""Pass 0 (B10): the committed source text still matches what was cut from the PDFs, each
subject's JEE units are found, every chapter's CBSE span starts at its own heading, and the
cut keeps only Paper 1's subject sections."""

import itertools

import pytest

from kshitij.graph import sources
from kshitij.graph.sources import SUBJECTS, jee_sections, load, recorded

UNITS = {"Mathematics": 14, "Physics": 20, "Chemistry": 20}
CHAPTERS = {"Mathematics": 27, "Physics": 29, "Chemistry": 21}


@pytest.mark.parametrize("subject", sorted(SUBJECTS))
def test_committed_text_matches_the_cut(subject: str) -> None:
    src = load(subject)
    assert recorded()[subject]["JEE"] == src.hashes["JEE"]
    assert recorded()[subject]["CBSE"] == src.hashes["CBSE"]
    assert all(line.strip() for line in (*src.jee, *src.cbse))  # blank lines dropped


@pytest.mark.parametrize("subject", sorted(SUBJECTS))
def test_every_jee_unit_is_found_in_order(subject: str) -> None:
    units = load(subject).units()
    assert [u.label for u in units] == [f"UNIT {n}" for n in range(1, UNITS[subject] + 1)]
    assert units[0].start <= 3
    assert all(a.end + 1 == b.start for a, b in itertools.pairwise(units))
    assert units[-1].end == len(load(subject).jee)


def test_unit_titles_read_from_the_heading() -> None:
    titles = {u.label: u.title for u in load("Chemistry").units()}
    assert titles["UNIT 1"] == "SOME BASIC CONCEPTS IN CHEMISTRY"
    assert titles["UNIT 15"] == "HYDROCARBONS"  # printed "UNITS 15:" in the syllabus
    assert load("Physics").units()[-1].title == "Experimental Skills"


@pytest.mark.parametrize("subject", sorted(SUBJECTS))
def test_each_chapter_span_starts_at_its_heading(subject: str) -> None:
    src = load(subject)
    assert len(src.chapters) == CHAPTERS[subject]
    assert [c.order for c in src.chapters] == list(range(1, len(src.chapters) + 1))
    assert len({c.chapter_id for c in src.chapters}) == len(src.chapters)
    for c in src.chapters:
        assert c.chapter_id.startswith(src.prefix + ".")
        assert c.cbse or c.jee_units, c.chapter_id
        if c.cbse:
            start, end = c.cbse
            assert 1 <= start <= end <= len(src.cbse)
            first = src.cbse[start - 1].lower()
            word = c.name.split()[0].strip(",&").lower()
            assert word[:5] in first, (c.chapter_id, first)
        for unit in c.jee_units:
            assert unit in {u.label for u in src.units()}
    graded = [(c.grade, c.number) for c in src.chapters if c.number]
    assert graded == sorted(graded)  # Class XI first, then NCERT order


def test_jee_only_chapters_name_their_units() -> None:
    physics = load("Physics").chapter("PHY.EXPERIMENTAL")
    assert (physics.cbse, physics.jee_units, physics.cites()) == (None, ("UNIT 20",), [])
    chemistry = load("Chemistry").chapter("CHE.S_P_BLOCK")
    assert chemistry.jee_units == ("UNIT 10",)
    assert chemistry.cbse is not None


def test_a_cite_resolves_to_its_line() -> None:
    src = load("Mathematics")
    assert src.line("JEE.1") == src.jee[0].strip()
    assert src.line(f"CBSE.{len(src.cbse)}") is not None
    for bad in ("JEE.0", f"JEE.{len(src.jee) + 1}", "NCERT.3", "JEE.x", "JEE.01"):
        assert src.line(bad) is None, bad
    assert src.numbered("CBSE", 44, 45).splitlines()[0].startswith("[CBSE.44] 1.")


def test_the_cut_keeps_paper_1_subject_sections_only() -> None:
    text = "\n".join(
        [
            "Syllabus for JEE (Main) - 2026",
            "MATHEMATICS UNIT 1: SETS:",
            "   sets",
            "",
            "        PHYSICS   ",
            "UNIT 1: Units",
            "\f        CHEMISTRY",
            "UNIT I: BASICS",
            "Syllabus for JEE (Main) Paper 2A (B.Arch.)",
            "Part -II APTITUDE TEST",
        ]
    )
    cut = jee_sections(text)
    assert cut == {
        "Mathematics": ["MATHEMATICS UNIT 1: SETS:", "   sets"],
        "Physics": ["        PHYSICS", "UNIT 1: Units"],
        "Chemistry": ["        CHEMISTRY", "UNIT I: BASICS"],
    }
    with pytest.raises(sources.SourceError, match="PHYSICS"):
        jee_sections("MATHEMATICS UNIT 1: X\nCHEMISTRY\nPaper 2A")
