"""The graph's checks (B10): a well-formed chapter passes; every hard rule fires on its own
break; the soft findings become flags; edges must point into the chapter, start at a known
concept or a new EXT node, repeat nothing and close no cycle with the approved edges."""

import copy
from typing import Any

import pytest

from kshitij.graph import rules
from kshitij.graph.sources import load

SRC = load("Mathematics")
SETS = SRC.chapter("MAT.SETS")  # CBSE.44-48


def chapter() -> dict[str, Any]:
    return {
        "chapter_id": "MAT.SETS",
        "nodes": [
            {"concept_id": "MAT.SETS.OPS", "level": 3, "parent_id": "MAT.SETS",
             "name": "Operations on sets", "sources": ["CBSE.44", "JEE.1"]},
            {"concept_id": "MAT.SETS.OPS.VENN", "level": 4, "parent_id": "MAT.SETS.OPS",
             "name": "Venn diagrams", "sources": ["CBSE.46"]},
            {"concept_id": "MAT.SETS.OPS.VENN.UNION", "level": 5,
             "parent_id": "MAT.SETS.OPS.VENN", "name": "Union of two sets",
             "sources": ["CBSE.46", "JEE.2"]},
            {"concept_id": "MAT.SETS.OPS.VENN.COMPLEMENT", "level": 5,
             "parent_id": "MAT.SETS.OPS.VENN", "name": "Complement of a set",
             "sources": ["CBSE.47"]},
        ],
    }  # fmt: skip


def codes(data: dict[str, Any]) -> list[str]:
    checks = rules.hierarchy_rules(SRC, SETS)
    model = rules.ChapterHierarchy.model_validate(data).model_dump(mode="json")
    return [v.rule for rule in checks for v in rule(model)]


def test_a_well_formed_chapter_passes() -> None:
    assert codes(chapter()) == []


def broken(path: tuple[int, str], value: object) -> dict[str, Any]:
    data = copy.deepcopy(chapter())
    data["nodes"][path[0]][path[1]] = value
    return data


@pytest.mark.parametrize(
    ("path", "value", "expected"),
    [
        ((0, "concept_id"), "MAT.OTHER.OPS", ["id_format", "parent", "leaf"]),
        ((1, "concept_id"), "MAT.SETS.OPS", ["id_unique", "level", "parent", "parent"]),
        ((1, "concept_id"), "mat.sets.ops.venn", ["id_format", "parent", "parent", "leaf"]),
        ((2, "parent_id"), "MAT.SETS.NOPE", ["parent"]),
        ((2, "parent_id"), "MAT.SETS.OPS", ["level"]),
        ((3, "name"), "union of two SETS!", ["sibling_name"]),
        ((3, "sources"), ["JEE.999"], ["citation"]),
        ((3, "sources"), ["CBSE.120"], ["citation"]),
    ],
)
def test_each_hard_rule_fires(path: tuple[int, str], value: object, expected: list[str]) -> None:
    assert codes(broken(path, value)) == expected


def test_branches_end_in_concepts_and_the_chapter_is_named() -> None:
    data = chapter()
    data["nodes"] = data["nodes"][:2]
    assert codes(data) == ["leaf", "leaf"]  # the subtopic has no child; no level-5 at all
    data = chapter()
    data["chapter_id"] = "MAT.TRIG"
    assert codes(data) == ["chapter"]


def test_a_jee_only_chapter_cites_jee_lines() -> None:
    physics = load("Physics")
    experimental = physics.chapter("PHY.EXPERIMENTAL")
    node = {
        "concept_id": "PHY.EXPERIMENTAL.VERNIER",
        "level": 3,
        "parent_id": "PHY.EXPERIMENTAL",
        "name": "Vernier callipers",
        "sources": ["CBSE.5"],
    }
    data = {"chapter_id": "PHY.EXPERIMENTAL", "nodes": [node]}
    found = [v for rule in rules.hierarchy_rules(physics, experimental) for v in rule(data)]
    assert [v.rule for v in found] == ["leaf", "leaf", "citation"]
    assert "cite JEE lines" in found[-1].message


def test_soft_findings_are_flags() -> None:
    assert [f["code"] for f in rules.hierarchy_flags(SRC, chapter())] == ["cbse_only"]
    data = chapter()
    for n in data["nodes"]:
        n["sources"] = [s for s in n["sources"] if s.startswith("CBSE")] or ["CBSE.44"]
    assert [f["code"] for f in rules.hierarchy_flags(SRC, data)] == [
        "no_jee",
        "cbse_only",
        "cbse_only",
    ]


def test_properties_return_exactly_the_concepts_given() -> None:
    phrasing = ["Find the union of A and B.", "Which set is the union?"]
    good: dict[str, Any] = {"nodes": [{"concept_id": "A", "typical_phrasing": phrasing}]}
    checks = rules.property_rules(["A"])
    assert [v for r in checks for v in r(good)] == []
    assert [v.rule for r in rules.property_rules(["A", "B"]) for v in r(good)] == ["nodes"]
    short = copy.deepcopy(good)
    short["nodes"][0]["typical_phrasing"][1] = "Why?"
    assert [v.rule for r in checks for v in r(short)] == ["phrasing"]


def edges(*pairs: tuple[str, str], new: list[dict[str, str]] | None = None) -> dict[str, Any]:
    return {
        "chapter_id": "MAT.TRIG",
        "edges": [
            {"from_concept_id": a, "to_concept_id": b, "prior_tier": "sometimes",
             "category": "topical", "reason": "It builds on the earlier idea."}
            for a, b in pairs
        ],
        "new_nodes": new or [],
    }  # fmt: skip


def edge_codes(data: dict[str, Any], approved: list[tuple[str, str]] | None = None) -> list[str]:
    checks = rules.edge_rules("MAT.TRIG", ["T1", "T2"], ["S1", "S2", "T1", "T2"], approved or [])
    return [v.rule for r in checks for v in r(data)]


def test_edges_point_into_the_chapter_from_known_concepts() -> None:
    assert edge_codes(edges(("S1", "T1"), ("T1", "T2"))) == []
    assert edge_codes(edges(("S1", "S2"))) == ["edge_target"]
    assert edge_codes(edges(("NOPE", "T1"))) == ["edge_source"]
    assert edge_codes(edges(("T1", "T1"))) == ["edge_self", "cycle"]
    assert edge_codes(edges(("S1", "T1"), ("S1", "T1"))) == ["edge_unique"]
    assert edge_codes(edges(("T2", "T1"), ("T1", "T2"))) == ["cycle"]
    # A cycle through the subject's approved edges counts too.
    assert edge_codes(edges(("T1", "T2")), approved=[("T2", "S1"), ("S1", "T1")]) == ["cycle"]


def test_new_foundational_nodes() -> None:
    ext = {"concept_id": "EXT.LINEAR_INEQ", "name": "Linear inequalities",
           "reason": "Every domain is solved as an inequality."}  # fmt: skip
    assert edge_codes(edges(("EXT.LINEAR_INEQ", "T1"), new=[ext])) == []
    bad = {**ext, "concept_id": "LINEAR"}
    assert edge_codes(edges(("LINEAR", "T1"), new=[bad])) == ["ext_id"]
    assert edge_codes(edges(("S1", "T1"), new=[ext])) == ["ext_unused"]
    known = {**ext, "concept_id": "S1"}
    assert edge_codes(edges(("S1", "T1"), new=[known])) == ["ext_id", "ext_id"]


def test_edge_flags() -> None:
    ext = {"concept_id": "EXT.ALGEBRA", "name": "Algebra", "reason": "Basic manipulation."}
    data = edges(("T2", "T1"), ("EXT.ALGEBRA", "T2"), new=[ext])
    flags = rules.edge_flags(data, {"T1": 3, "T2": 7})
    assert [(f["code"], f["field"]) for f in flags] == [
        ("later_chapter", "edges[0]"),
        ("ext_node", "new_nodes[0]"),
    ]


def test_find_cycle() -> None:
    assert rules.find_cycle([("a", "b"), ("b", "c")]) is None
    assert rules.find_cycle([("a", "b"), ("b", "c"), ("c", "a")]) == ["a", "b", "c", "a"]
    assert rules.find_cycle([]) is None


def test_edge_calls_get_a_longer_limit_than_the_gateway_default() -> None:
    """v0.35: Pass 3 timed out live at 60 s on later chapters; only its calls wait longer."""
    from kshitij.graph.builder import EDGES_TIMEOUT_SECONDS, edges_contract, properties_contract
    from kshitij.graph.sources import load
    from kshitij.llm.gateway import TIMEOUT_SECONDS

    chapter = load("Mathematics").chapters[0]
    edges = edges_contract("Mathematics", chapter, {}, [], {}, [], [])
    assert edges.timeout_seconds == EDGES_TIMEOUT_SECONDS == 150.0
    assert EDGES_TIMEOUT_SECONDS > TIMEOUT_SECONDS
    assert properties_contract("Mathematics", "b", []).timeout_seconds is None
