"""What each graph pass must return, and the checks it must pass (baseline §15.5 B10).

The same checks run on the model's output in the build loop and on a faculty edit in the
Studio, so nothing is approved that breaks them. Checks that need the database (an edge's
endpoints exist, the approved edges stay acyclic) run again when faculty approve.

Hard checks fail the attempt (repair, escalate, then the human queue). Soft findings are
flags on the review item for faculty: a concept only the CBSE syllabus supports, a chapter
that cites no JEE line, a near-duplicate concept, an edge from a later chapter, a new
foundational (EXT) node.
"""

import re
from collections import defaultdict
from collections.abc import Iterable
from typing import Any, Literal

from pydantic import Field

from kshitij.build.contract import Violation
from kshitij.graph.sources import CITE, Chapter, SubjectSources
from kshitij.kernel.models import StrictModel

SEGMENT = r"[A-Z0-9_]{1,40}"
EXT_ID = re.compile(rf"^EXT(\.{SEGMENT}){{1,4}}$")
PriorTier = Literal[
    "informed_high", "informed_high_strong", "sometimes", "informed_low", "uninformative"
]
MAX_NODES = 80
MAX_EDGES = 120


# --- Pass 1: one chapter's hierarchy ---------------------------------------------------------


class NodeIn(StrictModel):
    concept_id: str = Field(min_length=1, max_length=120)
    level: int = Field(ge=3, le=5)  # 3 topic group, 4 subtopic, 5 concept
    parent_id: str = Field(min_length=1, max_length=120)
    name: str = Field(min_length=1, max_length=160)
    sources: list[str] = Field(min_length=1, max_length=12)


class ChapterHierarchy(StrictModel):
    chapter_id: str
    nodes: list[NodeIn] = Field(min_length=1, max_length=MAX_NODES)


def _norm(name: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", name.lower()).split())


def hierarchy_rules(src: SubjectSources, chapter: Chapter) -> tuple[Any, ...]:
    """The hard checks for one chapter's Pass 1 output."""
    own = re.compile(rf"^{re.escape(chapter.chapter_id)}(\.{SEGMENT}){{1,3}}$")
    span = set(chapter.cites())

    def chapter_named(data: dict[str, Any]) -> list[Violation]:
        if data["chapter_id"] == chapter.chapter_id:
            return []
        return [Violation("chapter", "chapter_id", f"must be {chapter.chapter_id}")]

    def ids(data: dict[str, Any]) -> list[Violation]:
        out, seen = [], set()
        for i, n in enumerate(data["nodes"]):
            cid = n["concept_id"]
            if not own.match(cid):
                out.append(
                    Violation(
                        "id_format",
                        f"nodes[{i}].concept_id",
                        f"{cid!r} must be {chapter.chapter_id}. followed by 1-3 "
                        "UPPER_CASE segments",
                    )
                )
            if cid in seen:
                out.append(Violation("id_unique", f"nodes[{i}].concept_id", f"{cid} repeats"))
            seen.add(cid)
        return out

    def tree(data: dict[str, Any]) -> list[Violation]:
        nodes = data["nodes"]
        level = {n["concept_id"]: n["level"] for n in nodes}
        level[chapter.chapter_id] = 2
        children: dict[str, list[str]] = defaultdict(list)
        out = []
        for i, n in enumerate(nodes):
            parent = n["parent_id"]
            if parent not in level:
                out.append(Violation("parent", f"nodes[{i}].parent_id", f"{parent} is not a node"))
            elif level[parent] != n["level"] - 1:
                out.append(
                    Violation(
                        "level",
                        f"nodes[{i}].level",
                        f"a level-{n['level']} node's parent must be level "
                        f"{n['level'] - 1}, not {level[parent]}",
                    )
                )
            children[parent].append(n["concept_id"])
        for i, n in enumerate(nodes):
            if n["level"] < 5 and not children[n["concept_id"]]:
                out.append(
                    Violation(
                        "leaf",
                        f"nodes[{i}]",
                        f"{n['concept_id']} is level {n['level']} with no children; "
                        "every branch must end in level-5 concepts",
                    )
                )
        if not any(n["level"] == 5 for n in nodes):
            out.append(Violation("leaf", "nodes", "there must be at least one level-5 concept"))
        for parent, kids in children.items():
            names = [_norm(next(n["name"] for n in nodes if n["concept_id"] == k)) for k in kids]
            for dup in sorted({x for x in names if names.count(x) > 1}):
                out.append(
                    Violation(
                        "sibling_name", "nodes", f"two children of {parent} are both named {dup!r}"
                    )
                )
        return out

    def citations(data: dict[str, Any]) -> list[Violation]:
        out = []
        for i, n in enumerate(data["nodes"]):
            for cite in n["sources"]:
                if src.line(cite) is None:
                    out.append(
                        Violation(
                            "citation",
                            f"nodes[{i}].sources",
                            f"{cite} is not a line of the source text",
                        )
                    )
                elif cite.startswith("CBSE.") and span and cite not in span:
                    out.append(
                        Violation(
                            "citation",
                            f"nodes[{i}].sources",
                            f"{cite} is outside this chapter's CBSE lines "
                            f"(CBSE.{chapter.cbse[0] if chapter.cbse else 0}-"
                            f"{chapter.cbse[1] if chapter.cbse else 0})",
                        )
                    )
                elif cite.startswith("CBSE.") and not span:
                    out.append(
                        Violation(
                            "citation",
                            f"nodes[{i}].sources",
                            "this chapter has no CBSE lines; cite JEE lines",
                        )
                    )
        return out

    return (chapter_named, ids, tree, citations)


def hierarchy_flags(src: SubjectSources, data: dict[str, Any]) -> list[dict[str, Any]]:
    """Soft findings for faculty: concepts only the CBSE syllabus supports, a chapter with no
    JEE line at all."""
    flags = []
    cites = [c for n in data["nodes"] for c in n["sources"]]
    if not any(c.startswith("JEE.") for c in cites):
        flags.append(
            {
                "code": "no_jee",
                "field": "nodes",
                "message": "nothing in this chapter cites the JEE 2026 syllabus",
            }
        )
    for i, n in enumerate(data["nodes"]):
        if n["level"] == 5 and not any(c.startswith("JEE.") for c in n["sources"]):
            flags.append(
                {
                    "code": "cbse_only",
                    "field": f"nodes[{i}]",
                    "message": f"{n['concept_id']} cites only the CBSE syllabus; "
                    "check JEE 2026 examines it",
                }
            )
    return flags


# --- Pass 2: properties, 20 concepts per call ------------------------------------------------


class PhrasingIn(StrictModel):
    concept_id: str
    typical_phrasing: list[str] = Field(min_length=2, max_length=3)


class Properties(StrictModel):
    nodes: list[PhrasingIn] = Field(min_length=1, max_length=20)


def property_rules(expected: Iterable[str]) -> tuple[Any, ...]:
    want = sorted(expected)

    def same_nodes(data: dict[str, Any]) -> list[Violation]:
        got = sorted(n["concept_id"] for n in data["nodes"])
        if got == want:
            return []
        missing, extra = sorted(set(want) - set(got)), sorted(set(got) - set(want))
        return [
            Violation(
                "nodes",
                "nodes",
                f"missing {missing}, unexpected {extra}; "
                "return exactly the concepts given, once each",
            )
        ]

    def phrasing(data: dict[str, Any]) -> list[Violation]:
        out = []
        for i, n in enumerate(data["nodes"]):
            for j, p in enumerate(n["typical_phrasing"]):
                if not 10 <= len(p.strip()) <= 300:
                    out.append(
                        Violation(
                            "phrasing",
                            f"nodes[{i}].typical_phrasing[{j}]",
                            "must be a question stem of 10 to 300 characters",
                        )
                    )
        return out

    return (same_nodes, phrasing)


# --- Pass 3: prerequisite edges into one chapter ----------------------------------------------


class EdgeIn(StrictModel):
    from_concept_id: str
    to_concept_id: str
    prior_tier: PriorTier
    category: Literal["topical", "foundational"]
    reason: str = Field(min_length=10, max_length=300)


class ExtNodeIn(StrictModel):
    concept_id: str
    name: str = Field(min_length=1, max_length=160)
    reason: str = Field(min_length=10, max_length=300)


class ChapterEdges(StrictModel):
    chapter_id: str
    edges: list[EdgeIn] = Field(max_length=MAX_EDGES)
    new_nodes: list[ExtNodeIn] = Field(default_factory=list, max_length=5)


def find_cycle(edges: Iterable[tuple[str, str]]) -> list[str] | None:
    """A cycle in the prerequisite graph, as the node path that closes it, or None."""
    graph: dict[str, list[str]] = defaultdict(list)
    for a, b in edges:
        graph[a].append(b)
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(node: str) -> list[str] | None:
        state[node] = 1
        stack.append(node)
        for nxt in sorted(graph[node]):
            if state.get(nxt) == 1:
                return [*stack[stack.index(nxt) :], nxt]
            if nxt not in state:
                found = visit(nxt)
                if found:
                    return found
        stack.pop()
        state[node] = 2
        return None

    for start in sorted(graph):
        if start not in state:
            found = visit(start)
            if found:
                return found
    return None


def edge_rules(
    chapter_id: str,
    targets: Iterable[str],
    candidates: Iterable[str],
    approved: Iterable[tuple[str, str]] = (),
) -> tuple[Any, ...]:
    """Edges must point into this chapter's concepts, start at a known concept or a new
    EXT node, repeat nothing, and keep the subject's approved edges acyclic."""
    into, known, before = set(targets), set(candidates), list(approved)

    def chapter_named(data: dict[str, Any]) -> list[Violation]:
        if data["chapter_id"] == chapter_id:
            return []
        return [Violation("chapter", "chapter_id", f"must be {chapter_id}")]

    def new_nodes(data: dict[str, Any]) -> list[Violation]:
        out = []
        used = {e["from_concept_id"] for e in data["edges"]}
        for i, n in enumerate(data["new_nodes"]):
            if not EXT_ID.match(n["concept_id"]):
                out.append(
                    Violation(
                        "ext_id",
                        f"new_nodes[{i}].concept_id",
                        "a new foundational node's id is EXT. and UPPER_CASE segments",
                    )
                )
            if n["concept_id"] in known:
                out.append(
                    Violation(
                        "ext_id",
                        f"new_nodes[{i}].concept_id",
                        f"{n['concept_id']} already exists; use it in an edge instead",
                    )
                )
            if n["concept_id"] not in used:
                out.append(
                    Violation(
                        "ext_unused",
                        f"new_nodes[{i}]",
                        f"{n['concept_id']} is not the start of any edge",
                    )
                )
        return out

    def endpoints(data: dict[str, Any]) -> list[Violation]:
        out, seen = [], set()
        ext = {n["concept_id"] for n in data["new_nodes"]}
        for i, e in enumerate(data["edges"]):
            a, b = e["from_concept_id"], e["to_concept_id"]
            if b not in into:
                out.append(
                    Violation(
                        "edge_target",
                        f"edges[{i}].to_concept_id",
                        f"{b} is not a concept of {chapter_id}",
                    )
                )
            if a not in known and a not in ext:
                out.append(
                    Violation(
                        "edge_source",
                        f"edges[{i}].from_concept_id",
                        f"{a} is not a listed concept or a new EXT node",
                    )
                )
            if a == b:
                out.append(Violation("edge_self", f"edges[{i}]", f"{a} cannot precede itself"))
            if (a, b) in seen:
                out.append(Violation("edge_unique", f"edges[{i}]", f"{a} -> {b} repeats"))
            seen.add((a, b))
        return out

    def acyclic(data: dict[str, Any]) -> list[Violation]:
        mine = [(e["from_concept_id"], e["to_concept_id"]) for e in data["edges"]]
        cycle = find_cycle([*before, *mine])
        if cycle is None:
            return []
        return [Violation("cycle", "edges", "the edges make a cycle: " + " -> ".join(cycle))]

    return (chapter_named, new_nodes, endpoints, acyclic)


def edge_flags(data: dict[str, Any], order: dict[str, int]) -> list[dict[str, Any]]:
    """An edge whose prerequisite is taught in a later chapter; a new EXT node."""
    flags = []
    for i, e in enumerate(data["edges"]):
        a, b = e["from_concept_id"], e["to_concept_id"]
        if a in order and b in order and order[a] > order[b]:
            flags.append(
                {
                    "code": "later_chapter",
                    "field": f"edges[{i}]",
                    "message": f"{a} is taught after {b}; check the direction",
                }
            )
    for i, n in enumerate(data["new_nodes"]):
        flags.append(
            {
                "code": "ext_node",
                "field": f"new_nodes[{i}]",
                "message": f"new foundational node {n['concept_id']}: {n['name']}",
            }
        )
    return flags


def is_cite(value: str) -> bool:
    return CITE.match(value) is not None
