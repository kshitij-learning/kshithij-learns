"""Concept Mapper Signal 1: lexical patterns (doc 02 §3.4), kept as data and checked
against the locked manifest before a run uses them."""

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

PATTERNS = Path(__file__).parent / "data" / "lexical.toml"


@dataclass(frozen=True)
class Pattern:
    subject: str
    regex: re.Pattern[str]
    concept_id: str
    confidence: float


def load(path: Path = PATTERNS) -> tuple[list[Pattern], list[str]]:
    """The patterns, and every problem with them (a bad regex, a confidence outside 0..1)."""
    raw = tomllib.loads(path.read_text()).get("pattern", [])
    out, problems = [], []
    for i, p in enumerate(raw):
        try:
            regex = re.compile(str(p["regex"]), re.IGNORECASE)
            confidence = float(p["confidence"])
            if not 0 <= confidence <= 1:
                raise ValueError("confidence must be between 0 and 1")
            out.append(Pattern(str(p["subject"]), regex, str(p["concept_id"]), confidence))
        except (KeyError, ValueError, re.error) as exc:
            problems.append(f"pattern {i + 1}: {exc}")
    return out, problems


def check(patterns: list[Pattern], subject: str, locked: set[str]) -> list[str]:
    return [
        f"pattern for {p.concept_id!r} names a concept not in the locked {subject} manifest"
        for p in patterns
        if p.subject == subject and p.concept_id not in locked
    ]


def match(patterns: list[Pattern], subject: str, text: str) -> Pattern | None:
    return next((p for p in patterns if p.subject == subject and p.regex.search(text)), None)
