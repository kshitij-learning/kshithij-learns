"""Pass 0 (baseline §15.5 B10; doc 04 §2): the source text each subject's graph is built
from, cut in code with no model call.

`python -m kshitij.graph.sources cut` reads the owner's syllabus PDFs (git-ignored, in
`sources/cbse/`) through `pdftotext -layout`, keeps each subject's section of the JEE Main
2026 syllabus (Paper 1 only) and the whole CBSE senior-secondary syllabus for the subject,
drops blank lines and trailing spaces, and writes `data/<subject>/jee.txt` and `cbse.txt`
with their hashes in `data/sources.json`. Those files are committed, so every run reads the
same text and a test can check it.

A line is cited as `JEE.<n>` or `CBSE.<n>`: the n-th line (from 1) of that file. The
chapters, in NCERT order (B10 decision 1: the CBSE syllabus's own chapter lists stand in for
the NCERT tables of contents), are `data/<subject>/chapters.json`, each with the span of
CBSE lines that describes it; a test checks every chapter's name is on its first line.
"""

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from functools import cache
from pathlib import Path

DATA = Path(__file__).with_name("data")
SUBJECTS = {"Mathematics": "MAT", "Physics": "PHY", "Chemistry": "CHE"}
FOLDERS = {"Mathematics": "mathematics", "Physics": "physics", "Chemistry": "chemistry"}
SOURCE_NAMES = {
    "JEE": "Syllabus for JEE (Main) 2026, Paper 1 (NTA)",
    "CBSE": "CBSE Senior Secondary syllabus 2025-26",
}
CITE = re.compile(r"^(JEE|CBSE)\.([1-9][0-9]*)$")
JEE_UNIT = re.compile(r"^\s*(?:[A-Z]+\s+)?UNITS?\s*([0-9]+|[IVX]+)\s*:", re.IGNORECASE)
ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5}


class SourceError(ValueError):
    pass


def clean(text: str) -> list[str]:
    """Lines without trailing spaces or form feeds; blank lines dropped."""
    lines = (line.replace("\f", "").rstrip() for line in text.splitlines())
    return [line for line in lines if line.strip()]


def jee_sections(text: str) -> dict[str, list[str]]:
    """Paper 1's three subject sections. The NTA layout puts the first heading on the line
    "MATHEMATICS UNIT 1: ...", and "PHYSICS" and "CHEMISTRY" alone on a line; Paper 2A
    (B.Arch.) starts after Chemistry and is dropped."""
    lines = clean(text)

    def index(pattern: str, start: int = 0) -> int:
        for i in range(start, len(lines)):
            if re.search(pattern, lines[i]):
                return i
        raise SourceError(f"the JEE syllabus has no line matching {pattern!r}")

    maths = index(r"^\s*MATHEMATICS\s+UNIT\s*1\b")
    physics = index(r"^\s*PHYSICS\s*$", maths)
    chemistry = index(r"^\s*CHEMISTRY\s*$", physics)
    paper2 = index(r"Paper\s*2A", chemistry)
    return {
        "Mathematics": lines[maths:physics],
        "Physics": lines[physics:chemistry],
        "Chemistry": lines[chemistry:paper2],
    }


@dataclass(frozen=True)
class Chapter:
    """A chapter (graph level 2), in teaching order. `cbse` is its span of CBSE lines; a
    chapter the CBSE syllabus does not teach but JEE examines (s- and p-block, the
    experimental and practical units) names its JEE units instead or as well."""

    chapter_id: str
    name: str
    grade: int  # 11 or 12
    number: int  # its NCERT/CBSE number in that class; 0 for a JEE-only chapter
    order: int  # position in the subject, from 1: Class XI first
    cbse: tuple[int, int] | None
    jee_units: tuple[str, ...]

    def cites(self) -> list[str]:
        if self.cbse is None:
            return []
        return [f"CBSE.{n}" for n in range(self.cbse[0], self.cbse[1] + 1)]


@dataclass(frozen=True)
class Unit:
    """A JEE syllabus unit: its heading line and the lines up to the next unit."""

    label: str
    title: str
    start: int
    end: int


@dataclass(frozen=True)
class SubjectSources:
    subject: str
    prefix: str
    jee: tuple[str, ...]
    cbse: tuple[str, ...]
    chapters: tuple[Chapter, ...]
    hashes: dict[str, str]

    def line(self, cite: str) -> str | None:
        match = CITE.match(cite)
        if match is None:
            return None
        lines = self.jee if match.group(1) == "JEE" else self.cbse
        n = int(match.group(2))
        return lines[n - 1].strip() if n <= len(lines) else None

    def chapter(self, chapter_id: str) -> Chapter:
        for c in self.chapters:
            if c.chapter_id == chapter_id:
                return c
        raise KeyError(chapter_id)

    def units(self) -> list[Unit]:
        starts = [(i, m) for i, line in enumerate(self.jee, 1) if (m := JEE_UNIT.match(line))]
        units = []
        for k, (i, match) in enumerate(starts):
            end = starts[k + 1][0] - 1 if k + 1 < len(starts) else len(self.jee)
            label = match.group(1).upper()
            number = ROMAN.get(label, int(label) if label.isdigit() else 0)
            title = self.jee[i - 1][match.end() :].strip(" :")
            units.append(Unit(f"UNIT {number}", title, i, end))
        return units

    def numbered(self, source: str, start: int = 1, end: int | None = None) -> str:
        lines = self.jee if source == "JEE" else self.cbse
        last = len(lines) if end is None else end
        return "\n".join(f"[{source}.{n}] {lines[n - 1].strip()}" for n in range(start, last + 1))


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _read(subject: str, name: str) -> str:
    return (DATA / FOLDERS[subject] / name).read_text()


@cache
def load(subject: str) -> SubjectSources:
    if subject not in SUBJECTS:
        raise SourceError(f"no sources for {subject!r}; one of {', '.join(SUBJECTS)}")
    jee, cbse = _read(subject, "jee.txt"), _read(subject, "cbse.txt")
    chapters = tuple(
        Chapter(
            c["chapter_id"],
            c["name"],
            c["grade"],
            c["number"],
            i,
            tuple(c["cbse"]) if c["cbse"] else None,
            tuple(c["jee_units"]),
        )
        for i, c in enumerate(json.loads(_read(subject, "chapters.json")), 1)
    )
    return SubjectSources(
        subject,
        SUBJECTS[subject],
        tuple(jee.splitlines()),
        tuple(cbse.splitlines()),
        chapters,
        {"JEE": sha256(jee), "CBSE": sha256(cbse)},
    )


def recorded() -> dict[str, dict[str, str]]:
    """The hashes `cut` wrote: what the committed text must still match."""
    return json.loads((DATA / "sources.json").read_text())  # type: ignore[no-any-return]


def cut(jee_pdf: Path, cbse_pdfs: dict[str, Path]) -> dict[str, dict[str, str]]:
    from kshitij.papers.layout import extract  # pdftotext, as B11 reads papers

    sections = jee_sections("\f".join(extract(jee_pdf.read_bytes())))
    written: dict[str, dict[str, str]] = {}
    for subject, folder in FOLDERS.items():
        out = DATA / folder
        out.mkdir(parents=True, exist_ok=True)
        jee = "\n".join(sections[subject]) + "\n"
        cbse = "\n".join(clean("\f".join(extract(cbse_pdfs[subject].read_bytes())))) + "\n"
        (out / "jee.txt").write_text(jee)
        (out / "cbse.txt").write_text(cbse)
        written[subject] = {
            "JEE": sha256(jee),
            "CBSE": sha256(cbse),
            "JEE_file": jee_pdf.name,
            "CBSE_file": cbse_pdfs[subject].name,
        }
    (DATA / "sources.json").write_text(json.dumps(written, indent=2, sort_keys=True) + "\n")
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m kshitij.graph.sources")
    sub = parser.add_subparsers(dest="command", required=True)
    c = sub.add_parser("cut", help="cut the committed source text from the syllabus PDFs")
    c.add_argument("--jee", type=Path, required=True)
    c.add_argument("--mathematics", type=Path, required=True)
    c.add_argument("--physics", type=Path, required=True)
    c.add_argument("--chemistry", type=Path, required=True)
    args = parser.parse_args(argv)
    written = cut(
        args.jee,
        {"Mathematics": args.mathematics, "Physics": args.physics, "Chemistry": args.chemistry},
    )
    for subject, hashes in written.items():
        print(subject, hashes["JEE"][:12], hashes["CBSE"][:12])
    return 0


if __name__ == "__main__":
    sys.exit(main())
