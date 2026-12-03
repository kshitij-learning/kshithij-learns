"""The graph's rows: draft and approved nodes with their source lines, approved edges, and
what faculty decided per chapter (baseline §11; B10).

A chapter's state is its latest `graph_chapter` review item: none (not built), pending,
approved or edited (approved), or rejected. Faculty approval is what writes approved nodes
and the manifest rows; an approved chapter is never rebuilt. A re-run of a rejected chapter
keeps the ids of nodes it names the same way (same level, same parent, same name), so ids
stay stable across rebuilds.
"""

import json
import re
from dataclasses import dataclass, field
from typing import Any

from kshitij.graph import rules
from kshitij.graph.sources import Chapter, SubjectSources, load
from kshitij.review.model import Conn, Item, ReviewError

SUBJECT_OF_PREFIX = {"MAT": "Mathematics", "PHY": "Physics", "CHE": "Chemistry"}
EDGE = "prerequisite"


@dataclass
class ChapterState:
    chapter: Chapter
    state: str = "not_built"  # not_built | pending | approved | rejected
    item_id: str | None = None
    reason_code: str | None = None
    edges: str = "not_built"
    edges_item: str | None = None
    nodes: dict[int, int] = field(default_factory=dict)  # level -> count

    @property
    def excluded(self) -> bool:
        """Rejected as off-syllabus: left out of the graph, not rebuilt."""
        return self.state == "rejected" and self.reason_code == "off_syllabus"

    @property
    def done(self) -> bool:
        return self.state == "approved" or self.excluded


def subject_of(chapter_id: str) -> str:
    prefix = chapter_id.split(".", 1)[0]
    if prefix not in SUBJECT_OF_PREFIX:
        raise ReviewError(f"{chapter_id!r} is not a chapter of a known subject")
    return SUBJECT_OF_PREFIX[prefix]


def _norm(name: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", name.lower()).split())


async def record_sources(conn: Conn, src: SubjectSources) -> None:
    for source, lines in (("JEE", src.jee), ("CBSE", src.cbse)):
        await conn.execute(
            "INSERT INTO graph_sources (subject, source, sha256, file, lines) "
            "VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
            (src.subject, source, src.hashes[source], f"{source.lower()}.txt", len(lines)),
        )


async def stable_ids(
    conn: Conn, chapter: Chapter, nodes: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Give a rebuilt node the id an earlier build gave the same node (same level, same
    parent after renaming, same name)."""
    rows = await (
        await conn.execute(
            "SELECT concept_id, level, parent_id, name FROM concept_nodes "
            "WHERE chapter_id = %s AND concept_id <> %s",
            (chapter.chapter_id, chapter.chapter_id),
        )
    ).fetchall()
    old = {(int(r[1]), str(r[2]), _norm(str(r[3]))): str(r[0]) for r in rows}
    rename: dict[str, str] = {}
    taken: set[str] = set()
    out = []
    for n in sorted(nodes, key=lambda x: int(x["level"])):
        parent = rename.get(n["parent_id"], n["parent_id"])
        match = old.get((int(n["level"]), parent, _norm(n["name"])))
        new_id = match if match and match not in taken else n["concept_id"]
        rename[n["concept_id"]] = new_id
        taken.add(new_id)
        out.append({**n, "concept_id": new_id, "parent_id": parent})
    return out


async def write_chapter(
    conn: Conn,
    src: SubjectSources,
    chapter: Chapter,
    nodes: list[dict[str, Any]],
    status: str,
    by: str,
) -> None:
    """Replace a chapter's nodes (and their source lines) with these, at this status. The
    subject and chapter nodes are kept; the chapter takes the same status."""
    await conn.execute(
        "INSERT INTO concept_nodes (concept_id, subject, level, name, status, built_by) "
        "VALUES (%s, %s, 1, %s, %s, %s) ON CONFLICT (concept_id) DO UPDATE SET status = "
        "CASE WHEN concept_nodes.status = 'draft' THEN EXCLUDED.status "
        "ELSE concept_nodes.status END",
        (src.prefix, src.subject, src.subject, status, by),
    )
    await conn.execute(
        "INSERT INTO concept_nodes (concept_id, subject, level, parent_id, name, "
        "ncert_chapter_ref, chapter_id, position, status, built_by) "
        "VALUES (%s, %s, 2, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (concept_id) DO UPDATE SET "
        "name = EXCLUDED.name, status = EXCLUDED.status, built_by = EXCLUDED.built_by, "
        "updated_at = now()",
        (
            chapter.chapter_id,
            src.subject,
            src.prefix,
            chapter.name,
            _ref(chapter),
            chapter.chapter_id,
            chapter.order,
            status,
            by,
        ),
    )
    await conn.execute(
        "DELETE FROM concept_nodes WHERE chapter_id = %s AND concept_id <> %s",
        (chapter.chapter_id, chapter.chapter_id),
    )
    for position, n in enumerate(sorted(nodes, key=lambda x: int(x["level"])), 1):
        await conn.execute(
            "INSERT INTO concept_nodes (concept_id, subject, level, parent_id, name, "
            "ncert_chapter_ref, chapter_id, position, status, built_by) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                n["concept_id"],
                src.subject,
                n["level"],
                n["parent_id"],
                n["name"],
                _ref(chapter),
                chapter.chapter_id,
                position,
                status,
                by,
            ),
        )
        for cite in dict.fromkeys(n["sources"]):
            source, line = cite.split(".")
            await conn.execute(
                "INSERT INTO concept_sources (concept_id, source, line, text, source_sha256) "
                "VALUES (%s, %s, %s, %s, %s)",
                (n["concept_id"], source, int(line), src.line(cite), src.hashes[source]),
            )


def _ref(chapter: Chapter) -> str:
    grade = {11: "XI", 12: "XII"}[chapter.grade]
    if chapter.number:
        return f"Class {grade}, Ch {chapter.number}: {chapter.name}"
    return f"Class {grade}, JEE only: {chapter.name}"


async def locked(conn: Conn, subject: str) -> bool:
    row = await (
        await conn.execute("SELECT 1 FROM manifest_locks WHERE subject = %s", (subject,))
    ).fetchone()
    return row is not None


# --- review apply hooks -------------------------------------------------------------------


async def apply_chapter(conn: Conn, item: Item) -> None:
    """Faculty approved or edited a chapter: its nodes become approved and its concepts
    join the manifest. A rejection writes nothing; the drafts wait for a rebuild."""
    if item.state == "rejected" or item.final is None:
        return
    src = load(subject_of(item.entity_id))
    chapter = src.chapter(item.entity_id)
    if await locked(conn, src.subject):
        raise ReviewError(f"the manifest for {src.subject} is locked")
    nodes = await stable_ids(conn, chapter, item.final["nodes"])
    await write_chapter(conn, src, chapter, nodes, "approved", f"user:{item.decided_by}")
    topic = _topic_groups(chapter.chapter_id, nodes)
    await conn.execute("DELETE FROM node_manifest WHERE chapter = %s", (chapter.chapter_id,))
    for position, n in enumerate((n for n in nodes if n["level"] == 5), 1):
        await conn.execute(
            "INSERT INTO node_manifest (concept_id, subject, chapter, topic_group, position) "
            "VALUES (%s, %s, %s, %s, %s)",
            (n["concept_id"], src.subject, chapter.chapter_id, topic[n["concept_id"]], position),
        )


def _topic_groups(chapter_id: str, nodes: list[dict[str, Any]]) -> dict[str, str]:
    parent = {n["concept_id"]: n["parent_id"] for n in nodes}
    out = {}
    for n in nodes:
        node = n["concept_id"]
        while parent.get(node) not in (chapter_id, None):
            node = parent[node]
        out[n["concept_id"]] = node
    return out


async def apply_properties(conn: Conn, item: Item) -> None:
    if item.state == "rejected" or item.final is None:
        return
    for n in item.final["nodes"]:
        await conn.execute(
            "UPDATE concept_nodes SET typical_phrasing = %s, enrichment_status = 'done', "
            "updated_at = now() "
            "WHERE concept_id = %s AND status = 'approved'",
            (json.dumps(n["typical_phrasing"]), n["concept_id"]),
        )


async def write_properties(conn: Conn, nodes: list[dict[str, Any]]) -> None:
    for n in nodes:
        await conn.execute(
            "UPDATE concept_nodes SET typical_phrasing = %s, enrichment_status = 'done', "
            "updated_at = now() "
            "WHERE concept_id = %s",
            (json.dumps(n["typical_phrasing"]), n["concept_id"]),
        )


async def edge_context(
    conn: Conn, subject: str, chapter_id: str
) -> tuple[list[str], dict[str, int], list[tuple[str, str]], list[tuple[str, str]]]:
    """The chapter's approved concepts (the targets), every approved concept and EXT node of
    the subject with its chapter order (the candidates), and the subject's approved edges
    that do not end in this chapter."""
    rows = await (
        await conn.execute(
            "SELECT c.concept_id, c.chapter_id, coalesce(ch.position, 0) FROM concept_nodes c "
            "LEFT JOIN concept_nodes ch ON ch.concept_id = c.chapter_id "
            "WHERE c.subject = %s AND c.level = 5 AND c.status <> 'draft' AND NOT c.fixture "
            "ORDER BY 3, c.chapter_id, c.position",
            (subject,),
        )
    ).fetchall()
    targets = [str(r[0]) for r in rows if r[1] == chapter_id]
    order = {str(r[0]): int(r[2]) for r in rows}
    ext = await (
        await conn.execute(
            "SELECT concept_id, name FROM concept_nodes WHERE subject = %s "
            "AND concept_id LIKE 'EXT.%%' AND status <> 'draft' ORDER BY concept_id",
            (subject,),
        )
    ).fetchall()
    edges = await (
        await conn.execute(
            "SELECT e.from_concept_id, e.to_concept_id FROM concept_edges e "
            "JOIN concept_nodes t ON t.concept_id = e.to_concept_id "
            "WHERE e.edge_type = %s AND t.subject = %s AND t.chapter_id IS DISTINCT FROM %s",
            (EDGE, subject, chapter_id),
        )
    ).fetchall()
    return (
        targets,
        order,
        [(str(r[0]), str(r[1])) for r in ext],
        [(str(r[0]), str(r[1])) for r in edges],
    )


async def apply_edges(conn: Conn, item: Item) -> None:
    """Faculty approved or edited a chapter's edges: check them against the subject as it is
    now (endpoints approved, no cycle), then write them and any new EXT node."""
    if item.state == "rejected" or item.final is None:
        return
    subject, chapter_id = subject_of(item.entity_id), item.entity_id
    if await locked(conn, subject):
        raise ReviewError(f"the manifest for {subject} is locked")
    targets, order, ext, approved = await edge_context(conn, subject, chapter_id)
    data = rules.ChapterEdges.model_validate(item.final).model_dump(mode="json")
    candidates = [*order, *(e for e, _ in ext)]
    broken = [
        v.text()
        for rule in rules.edge_rules(chapter_id, targets, candidates, approved)
        for v in rule(data)
    ]
    if broken:
        raise ReviewError("; ".join(broken))
    by = f"user:{item.decided_by}"
    for n in data["new_nodes"]:
        await conn.execute(
            "INSERT INTO concept_nodes (concept_id, subject, level, name, status, built_by) "
            "VALUES (%s, %s, 5, %s, 'approved', %s)",
            (n["concept_id"], subject, n["name"], by),
        )
    await conn.execute(
        "DELETE FROM concept_edges WHERE edge_type = %s AND to_concept_id = ANY(%s)",
        (EDGE, targets),
    )
    flags = {f["field"]: f for f in rules.edge_flags(data, order)}
    for i, e in enumerate(data["edges"]):
        flag = flags.get(f"edges[{i}]")
        await conn.execute(
            "INSERT INTO concept_edges (from_concept_id, to_concept_id, edge_type, prior_tier, "
            "reason, flags, faculty_approved, approved_by, approved_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, true, %s, now())",
            (
                e["from_concept_id"],
                e["to_concept_id"],
                EDGE,
                e["prior_tier"],
                f"{e['category']}: {e['reason']}",
                json.dumps([flag] if flag else []),
                item.decided_by,
            ),
        )


# --- what faculty decided --------------------------------------------------------------------


async def chapter_states(conn: Conn, src: SubjectSources) -> dict[str, ChapterState]:
    states = {c.chapter_id: ChapterState(c) for c in src.chapters}
    rows = await (
        await conn.execute(
            "SELECT DISTINCT ON (i.kind, i.entity_id) i.kind, i.entity_id, i.state, "
            "i.item_id::text, (SELECT a.reason_code FROM review_actions a "
            "WHERE a.item_id = i.item_id AND a.action = 'reject' LIMIT 1) "
            "FROM review_items i WHERE i.kind IN ('graph_chapter', 'graph_edges') "
            "AND i.subject = %s ORDER BY i.kind, i.entity_id, i.created_at DESC",
            (src.subject,),
        )
    ).fetchall()
    for kind, entity, state, item_id, code in rows:
        found = states.get(str(entity))
        if found is None:
            continue
        decided = "approved" if state in ("approved", "edited") else str(state)
        if kind == "graph_chapter":
            found.state, found.item_id, found.reason_code = decided, item_id, code
        else:
            found.edges, found.edges_item = decided, item_id
    counts = await (
        await conn.execute(
            "SELECT chapter_id, level, count(*) FROM concept_nodes WHERE subject = %s "
            "AND chapter_id IS NOT NULL AND level > 2 GROUP BY 1, 2",
            (src.subject,),
        )
    ).fetchall()
    for chapter_id, level, count in counts:
        if str(chapter_id) in states:
            states[str(chapter_id)].nodes[int(level)] = int(count)
    return states
