"""L1, the core factsheet (baseline §15.5 B20; doc 06), reconciled to one contract (C6).

One factsheet per locked concept: definitions, formulae, the solution path as a tree, and
the execution slips ("traps") a student makes on the way. The contract is the single
source of truth for the prompt's schema, the rules and the table (C6). Decided with the
owner on 8 Dec 2026 (baseline v0.34):

- **Counts are not the model's.** Doc 06's `jee_evidence`, `freq` and `section` are counts;
  they come from SQL over the mapped papers (S1) and are stored beside the factsheet as
  `evidence` when faculty approve it. HIGH/MEDIUM/LOW is L2's (B21), not L1's.
- **The context is the concept's mapped past-paper questions** (doc 06 §3), approved and not
  fixture, with its syllabus lines and phrasings. A concept with none is built from the
  syllabus alone and flagged `no_evidence` for faculty.
- **The tree is a flat list of steps**, each naming its parent (the root's is empty), so the
  response schema needs no recursion. `wrong_branches` stay empty until L5 is approved: the
  back-link pass (B25) fills them with misconception ids.
- **Formulae** carry ids that the steps use; every formula is used by some step. A concept
  with no formula says why in `no_formulae_reason`, so faculty can approve it.
"""

import re
from typing import Any

from pydantic import Field

from kshitij.build.contract import Violation
from kshitij.content.cards import balanced_latex
from kshitij.kernel.models import StrictModel

LAYER = "L1"
KIND = "layer_l1"
ENTITY = "concept_factsheet"
MAX_QUESTIONS = 12  # past-paper questions sent per concept: the newest first
FORMULA_ID = re.compile(r"^F\d{1,2}$")
STEP_ID = re.compile(r"^S\d{1,2}$")


class Definition(StrictModel):
    term: str = Field(min_length=1, max_length=160)
    text: str = Field(min_length=1, max_length=1200)


class Formula(StrictModel):
    id: str = Field(min_length=2, max_length=4)
    name: str = Field(min_length=1, max_length=160)
    latex: str = Field(min_length=1, max_length=600)
    conditions: str = Field(default="", max_length=400)


class Step(StrictModel):
    id: str = Field(min_length=2, max_length=4)
    parent: str = Field(default="", max_length=4)  # "" for the root
    action: str = Field(min_length=1, max_length=600)
    uses: list[str] = Field(default=[], max_length=8)
    wrong_branches: list[str] = Field(default=[], max_length=8)  # L5 ids, filled by B25


class Factsheet(StrictModel):
    concept_id: str = Field(min_length=1, max_length=120)
    definitions: list[Definition] = Field(min_length=1, max_length=8)
    formulae: list[Formula] = Field(default=[], max_length=15)
    no_formulae_reason: str = Field(default="", max_length=400)
    solution_path: list[Step] = Field(min_length=2, max_length=25)
    traps: list[str] = Field(min_length=2, max_length=4)


def _v(rule: str, field: str, message: str) -> list[Violation]:
    return [Violation(rule, field, message)]


def concept_named(concept_id: str) -> Any:
    def rule(data: dict[str, Any]) -> list[Violation]:
        if data["concept_id"] == concept_id:
            return []
        return _v("concept_named", "concept_id", f"must be {concept_id!r}")

    return rule


def formulae_or_reason(data: dict[str, Any]) -> list[Violation]:
    has, reason = bool(data["formulae"]), bool(data["no_formulae_reason"].strip())
    if has == reason:
        why = "give formulae or say why there are none, not both" if has else "is empty"
        return _v("formulae_or_reason", "formulae", why)
    return []


def ids(data: dict[str, Any]) -> list[Violation]:
    found: list[Violation] = []
    for name, items, pattern in (
        ("formulae", data["formulae"], FORMULA_ID),
        ("solution_path", data["solution_path"], STEP_ID),
    ):
        seen: set[str] = set()
        for i, item in enumerate(items):
            if not pattern.match(item["id"]):
                found += _v(
                    "ids", f"{name}[{i}].id", f"{item['id']!r} is not like {pattern.pattern}"
                )
            if item["id"] in seen:
                found += _v("ids", f"{name}[{i}].id", f"{item['id']!r} is used twice")
            seen.add(item["id"])
    return found


def tree(data: dict[str, Any]) -> list[Violation]:
    """One root; every other step's parent is a step listed before it (so no cycle)."""
    steps = data["solution_path"]
    roots = [s["id"] for s in steps if not s["parent"]]
    found = (
        []
        if len(roots) == 1 and not steps[0]["parent"]
        else _v("tree", "solution_path", f"needs exactly one root, listed first; found {roots}")
    )
    earlier: set[str] = set()
    for i, s in enumerate(steps):
        if s["parent"] and s["parent"] not in earlier:
            found += _v(
                "tree", f"solution_path[{i}].parent", f"{s['parent']!r} is not an earlier step"
            )
        earlier.add(s["id"])
    return found


def formulae_used(data: dict[str, Any]) -> list[Violation]:
    known = {f["id"] for f in data["formulae"]}
    used = {u for s in data["solution_path"] for u in s["uses"]}
    found = [
        Violation("formulae_used", f"solution_path[{i}].uses", f"{u!r} is not a formula")
        for i, s in enumerate(data["solution_path"])
        for u in s["uses"]
        if u not in known
    ]
    found += [
        Violation("formulae_used", "formulae", f"{f} is used by no step")
        for f in sorted(known - used)
    ]
    return found


def no_wrong_branches(data: dict[str, Any]) -> list[Violation]:
    return [
        Violation(
            "no_wrong_branches",
            f"solution_path[{i}].wrong_branches",
            "stays empty until L5 is approved (the B25 back-link fills it)",
        )
        for i, s in enumerate(data["solution_path"])
        if s["wrong_branches"]
    ]


def traps_distinct(data: dict[str, Any]) -> list[Violation]:
    norm = [" ".join(t.lower().split()) for t in data["traps"]]
    if len(set(norm)) == len(norm):
        return []
    return _v("traps_distinct", "traps", "two traps say the same thing")


def texts(data: dict[str, Any]) -> list[tuple[str, str]]:
    out = [(f"definitions[{i}].{k}", d[k]) for i, d in enumerate(data["definitions"])
           for k in ("term", "text")]  # fmt: skip
    for i, f in enumerate(data["formulae"]):
        out += [(f"formulae[{i}].{k}", f[k]) for k in ("name", "latex", "conditions") if f[k]]
    out += [
        (f"solution_path[{i}].action", s["action"]) for i, s in enumerate(data["solution_path"])
    ]
    out += [(f"traps[{i}]", t) for i, t in enumerate(data["traps"])]
    if data["no_formulae_reason"]:
        out.append(("no_formulae_reason", data["no_formulae_reason"]))
    return out


def latex(data: dict[str, Any]) -> list[Violation]:
    found: list[Violation] = []
    for field, text in texts(data):
        try:
            balanced_latex(text)
        except ValueError as exc:
            found += _v("latex", field, str(exc))
    return found


RULES = (formulae_or_reason, ids, tree, formulae_used, no_wrong_branches, traps_distinct, latex)


def rules_for(concept_id: str) -> tuple[Any, ...]:
    return (concept_named(concept_id), *RULES)


# --- context ---------------------------------------------------------------------------------


def question_block(n: int, q: tuple[Any, ...], options: list[tuple[str, str, bool]]) -> str:
    """One past-paper question as the prompt shows it, its correct answer marked."""
    _, paper_id, section, qtype, text, answer = q
    head = f"Q{n} ({paper_id}, {section or 'section ?'}, {qtype}): {text}"
    lines = [head]
    lines += [f"  {label}) {o}{'   [correct]' if ok else ''}" for label, o, ok in options]
    if qtype != "MCQ":
        lines.append(f"  Answer: {answer or 'not keyed yet'}")
    return "\n".join(lines)
