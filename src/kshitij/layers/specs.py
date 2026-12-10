"""What each layer reads, checks and writes (B20 L1; B21 L2, L3, L4; B22 L9 core; B23 L5).

A layer's spec says which contract builds it, which layer must be approved first (§6.1's
order L1 -> L2 -> L3 -> L4 -> L9 core -> L5, L5 also needing the subject's locked
vocabulary), how one concept's context is read from Postgres, and what
faculty approval writes. Counts are always SQL's (S1). A concept whose layer would be
invented from nothing (L2 with no mapped question, L4 with no locked prerequisite) is staged
without a model call, flagged, so faculty still decide it.
"""

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from kshitij.build.contract import Context
from kshitij.layers import l1, l2, l3, l4, l5, l9
from kshitij.llm.routing import Tier
from kshitij.review.model import Conn, Item, ReviewError, ReviewKind


class LayerError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code = status, code


@dataclass(frozen=True)
class Prepared:
    """One concept's build input: the context and rules for a model call, or a payload to
    stage as it is (`direct`), and this run's own flags."""

    context: Context
    rules: tuple[Any, ...]
    flags: tuple[dict[str, Any], ...] = ()
    direct: dict[str, Any] | None = None


@dataclass(frozen=True)
class Spec:
    layer: str
    kind: str
    entity: str
    tier: Tier
    schema: type[BaseModel]
    after: str | None
    approved_sql: str  # concept ids approved in this layer, among %s
    prepare: Callable[[Conn, str], Awaitable[Prepared]]
    record: Callable[[Conn, str], Awaitable[dict[str, Any] | None]]
    validate: Callable[[dict[str, Any]], list[str]]
    apply: Callable[[Conn, Item], Awaitable[None]]

    @property
    def prompt_version(self) -> str:
        return f"{self.kind}/v1"


def flag(code: str, message: str) -> dict[str, Any]:
    return {"code": code, "field": "$", "message": message}


# --- shared reads ----------------------------------------------------------------------------


async def evidence(conn: Conn, concept_id: str) -> dict[str, Any]:
    """How the mapped papers test this concept, counted in SQL (S1): questions with it as the
    primary concept, as a supporting one only, by type and section, and sessions it
    appeared in out of the sessions ingested (the L2 rows B15 writes)."""
    rows = await (
        await conn.execute(
            "SELECT q.primary_concept_id = %(c)s, q.question_type, coalesce(q.section, '') "
            "FROM questions q WHERE NOT q.fixture AND q.status IN ('approved', 'published') "
            "AND (q.primary_concept_id = %(c)s OR EXISTS (SELECT 1 FROM "
            "question_supporting_concepts s WHERE s.question_id = q.question_id "
            "AND s.concept_id = %(c)s))",
            {"c": concept_id},
        )
    ).fetchall()
    sessions = await (
        await conn.execute(
            "SELECT count(*) FILTER (WHERE appeared), count(*) "
            "FROM exam_overlay_yearly_frequency WHERE concept_id = %s",
            (concept_id,),
        )
    ).fetchone()
    primary = [r for r in rows if r[0]]
    by_section: dict[str, int] = {}
    for r in primary:
        by_section[r[2] or "unknown"] = by_section.get(r[2] or "unknown", 0) + 1
    return {
        "questions": len(primary),
        "supporting_only": len(rows) - len(primary),
        "mcq": sum(1 for r in primary if r[1] == "MCQ"),
        "numeric": sum(1 for r in primary if r[1] != "MCQ"),
        "by_section": by_section,
        "sessions_appeared": int(sessions[0]) if sessions else 0,
        "sessions_total": int(sessions[1]) if sessions else 0,
    }


@dataclass(frozen=True)
class Node:
    concept_id: str
    name: str
    subject: str
    path: str
    phrasings: list[str]


async def node(conn: Conn, concept_id: str) -> Node:
    row = await (
        await conn.execute(
            "SELECT c.name, c.subject, coalesce(c.typical_phrasing, '[]'::jsonb), "
            "m.chapter, m.topic_group, "
            "(SELECT name FROM concept_nodes WHERE concept_id = m.chapter), "
            "(SELECT name FROM concept_nodes WHERE concept_id = m.topic_group), "
            "(SELECT name FROM concept_nodes WHERE concept_id = c.parent_id) "
            "FROM concept_nodes c JOIN node_manifest m USING (concept_id) "
            "WHERE c.concept_id = %s",
            (concept_id,),
        )
    ).fetchone()
    if row is None:
        raise LayerError(404, "not_found", f"{concept_id!r} is not in the manifest")
    path = " > ".join(str(p) for p in (row[5] or row[3], row[6] or row[4], row[7]) if p)
    return Node(concept_id, str(row[0]), str(row[1]), path, [str(p) for p in row[2]])


async def past_questions(conn: Conn, concept_id: str) -> list[str]:
    """Up to MAX_QUESTIONS approved, non-fixture questions with this primary concept, newest
    paper first, each with its options and the correct one marked. Drafts are never sent."""
    questions = await (
        await conn.execute(
            "SELECT question_id, paper_id, section, question_type, question_text, "
            "correct_answer FROM questions WHERE primary_concept_id = %s "
            "AND NOT fixture AND status IN ('approved', 'published') "
            "ORDER BY paper_id DESC, order_in_paper LIMIT %s",
            (concept_id, l1.MAX_QUESTIONS),
        )
    ).fetchall()
    blocks = []
    for n, q in enumerate(questions, 1):
        options = await (
            await conn.execute(
                "SELECT option_label, option_text, is_correct FROM question_options "
                "WHERE question_id = %s ORDER BY option_label",
                (q[0],),
            )
        ).fetchall()
        blocks.append(l1.question_block(n, q, [(str(o[0]), str(o[1]), bool(o[2]))
                                               for o in options]))  # fmt: skip
    return blocks


async def locked(conn: Conn, concept_id: str) -> None:
    found = await (
        await conn.execute(
            "SELECT 1 FROM node_manifest m JOIN manifest_locks l USING (subject) "
            "WHERE m.concept_id = %s",
            (concept_id,),
        )
    ).fetchone()
    if found is None:
        raise ReviewError(f"{concept_id} is not in a locked manifest")


def parse(schema: type[BaseModel], item: Item) -> dict[str, Any]:
    data = schema.model_validate(item.final).model_dump(mode="json")
    if data["concept_id"] != item.entity_id:
        raise ReviewError(f"concept_id: must stay {item.entity_id!r}")
    return data


def checked(schema: type[BaseModel], rules: Callable[[str], tuple[Any, ...]]) -> Any:
    """A faculty edit passes the same checks as the model's output (B18)."""

    def validate(payload: dict[str, Any]) -> list[str]:
        try:
            data = schema.model_validate(payload).model_dump(mode="json")
        except ValueError as exc:
            return [" ".join(str(exc).split())]
        return [v.text() for rule in rules(data["concept_id"]) for v in rule(data)]

    return validate


def facts(counted: dict[str, Any]) -> str:
    sections = ", ".join(f"{k}: {v}" for k, v in sorted(counted["by_section"].items()))
    return (
        f"- Sessions ingested: {counted['sessions_total']}; this concept appeared in "
        f"{counted['sessions_appeared']} of them\n"
        f"- Questions with it as the main concept: {counted['questions']} "
        f"({counted['mcq']} MCQ, {counted['numeric']} numeric); by section: {sections or 'none'}\n"
        f"- Questions where it is only a supporting concept: {counted['supporting_only']}"
    )


async def factsheet_text(conn: Conn, concept_id: str) -> str:
    row = await (
        await conn.execute(
            "SELECT definitions, formulae, no_formulae_reason FROM concept_factsheets "
            "WHERE concept_id = %s AND faculty_approved",
            (concept_id,),
        )
    ).fetchone()
    if row is None:
        return "(no approved factsheet)"
    lines = [f"- {d['term']}: {d['text']}" for d in row[0]]
    lines += [f"- {f['id']} {f['name']}: {f['latex']}" for f in row[1] or []]
    if row[2]:
        lines.append(f"- No formulae: {row[2]}")
    return "\n".join(lines)


# --- L1 --------------------------------------------------------------------------------------


async def prepare_l1(conn: Conn, concept_id: str) -> Prepared:
    n = await node(conn, concept_id)
    sources = await (
        await conn.execute(
            "SELECT source, line, text FROM concept_sources WHERE concept_id = %s "
            "ORDER BY source DESC, line",
            (concept_id,),
        )
    ).fetchall()
    blocks = await past_questions(conn, concept_id)
    syllabus = "\n".join(f"[{s[0]}.{s[1]}] {s[2]}" for s in sources) or "(no cited lines)"
    past = "\n\n".join(blocks) or "(no past-paper question is mapped to this concept yet)"
    variables = {
        "concept_id": concept_id,
        "concept_name": n.name,
        "subject": n.subject,
        "path": n.path,
        "syllabus": syllabus,
        "phrasings": "\n".join(f"- {p}" for p in n.phrasings) or "(none)",
        "questions": past,
    }
    shown = (
        f"{concept_id}: {n.name}\n{n.path}\n\nSyllabus lines:\n{syllabus}\n\n"
        f"Past-paper questions ({len(blocks)}):\n\n{past}"
    )
    source = {"kind": "text", "title": f"L1 sources for {concept_id}", "text": shown}
    context = Context(variables, source, (f"concept:{concept_id}",))
    flags = () if blocks else (flag("no_evidence", "no past-paper question is mapped to this "
                                    "concept; built from the syllabus alone"),)  # fmt: skip
    return Prepared(context, l1.rules_for(concept_id), flags)


async def record_l1(conn: Conn, concept_id: str) -> dict[str, Any] | None:
    sheet = await (
        await conn.execute(
            "SELECT definitions, formulae, no_formulae_reason, solution_path_tree, traps, "
            "evidence, approved_by, approved_at, item_id FROM concept_factsheets "
            "WHERE concept_id = %s AND faculty_approved",
            (concept_id,),
        )
    ).fetchone()
    if sheet is None:
        return None
    return {
        "content": {
            "concept_id": concept_id,
            "definitions": sheet[0],
            "formulae": sheet[1],
            "no_formulae_reason": sheet[2] or "",
            "solution_path": sheet[3],
            "traps": sheet[4],
        },
        "evidence": sheet[5],
        "approved_by": sheet[6],
        "approved_at": sheet[7],
    }


async def apply_l1(conn: Conn, item: Item) -> None:
    if item.state == "rejected" or item.final is None:
        return
    data = parse(l1.Factsheet, item)
    await locked(conn, item.entity_id)
    counted = await evidence(conn, item.entity_id)
    await conn.execute(
        "INSERT INTO concept_factsheets (concept_id, definitions, formulae, no_formulae_reason, "
        "solution_path_tree, traps, evidence, prompt_version, item_id, faculty_approved, "
        "approved_by, approved_at, updated_at) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, true, %s, now(), now()) "
        "ON CONFLICT (concept_id) DO UPDATE SET definitions = excluded.definitions, "
        "formulae = excluded.formulae, no_formulae_reason = excluded.no_formulae_reason, "
        "solution_path_tree = excluded.solution_path_tree, traps = excluded.traps, "
        "evidence = excluded.evidence, prompt_version = excluded.prompt_version, "
        "item_id = excluded.item_id, faculty_approved = true, "
        "approved_by = excluded.approved_by, approved_at = now(), updated_at = now()",
        (
            item.entity_id,
            json.dumps(data["definitions"]),
            json.dumps(data["formulae"]),
            data["no_formulae_reason"] or None,
            json.dumps(data["solution_path"]),
            json.dumps(data["traps"]),
            json.dumps(counted),
            "layer_l1/v1",
            item.item_id,
            item.decided_by,
        ),
    )


# --- L2 --------------------------------------------------------------------------------------


async def prepare_l2(conn: Conn, concept_id: str) -> Prepared:
    n = await node(conn, concept_id)
    counted = await evidence(conn, concept_id)
    blocks = await past_questions(conn, concept_id)
    known = facts(counted)
    sheet = await factsheet_text(conn, concept_id)
    shown = (
        f"{concept_id}: {n.name}\n{n.path}\n\nCounted in SQL:\n{known}\n\n"
        f"Past-paper questions ({len(blocks)}):\n\n" + ("\n\n".join(blocks) or "(none)")
    )
    source = {"kind": "text", "title": f"L2 sources for {concept_id}", "text": shown}
    variables = {
        "concept_id": concept_id,
        "concept_name": n.name,
        "path": n.path,
        "facts": known,
        "factsheet": sheet,
        "questions": "\n\n".join(blocks),
    }
    context = Context(variables, source, (f"concept:{concept_id}",))
    if not blocks:
        empty: dict[str, Any] = {"concept_id": concept_id, "templates": [], "difficulty": None,
                 "difficulty_reason": ""}  # fmt: skip
        note = flag("no_evidence", "no past-paper question is mapped to this concept: staged "
                    "counts-only (LOW, no templates) without a model call")  # fmt: skip
        return Prepared(context, l2.edit_rules_for(concept_id), (note,), empty)
    return Prepared(context, l2.rules_for(concept_id))


async def record_l2(conn: Conn, concept_id: str) -> dict[str, Any] | None:
    row = await (
        await conn.execute(
            "SELECT weightage, question_templates, difficulty_label, difficulty_reason, "
            "evidence, approved_by, approved_at FROM exam_overlays "
            "WHERE concept_id = %s AND exam_type = %s AND faculty_approved",
            (concept_id, l2.EXAM_TYPE),
        )
    ).fetchone()
    if row is None:
        return None
    return {
        "content": {
            "concept_id": concept_id,
            "weightage": row[0],
            "templates": row[1],
            "difficulty": row[2],
            "difficulty_reason": row[3] or "",
        },
        "evidence": row[4],
        "approved_by": row[5],
        "approved_at": row[6],
    }


async def apply_l2(conn: Conn, item: Item) -> None:
    if item.state == "rejected" or item.final is None:
        return
    data = parse(l2.Overlay, item)
    await locked(conn, item.entity_id)
    counted = await evidence(conn, item.entity_id)
    if counted["questions"] and not data["templates"]:
        raise ReviewError("templates: this concept has past questions; give 1 to 5 shapes")
    if data["templates"] and (data["difficulty"] is None or not data["difficulty_reason"]):
        raise ReviewError("difficulty: give a difficulty and its reason")
    low, high = l2.DIFFICULTY_RANGE.get(data["difficulty"] or "", (None, None))
    await conn.execute(
        "INSERT INTO exam_overlays (concept_id, exam_type, in_scope, weightage, "
        "difficulty_range, question_templates, difficulty_label, difficulty_reason, evidence, "
        "prompt_version, item_id, faculty_approved, approved_by, approved_at, updated_at) "
        "VALUES (%s, %s, true, %s, int4range(%s, %s, '[]'), %s, %s, %s, %s, %s, %s, true, %s, "
        "now(), now()) ON CONFLICT (concept_id, exam_type) DO UPDATE SET "
        "weightage = excluded.weightage, difficulty_range = excluded.difficulty_range, "
        "question_templates = excluded.question_templates, "
        "difficulty_label = excluded.difficulty_label, "
        "difficulty_reason = excluded.difficulty_reason, evidence = excluded.evidence, "
        "prompt_version = excluded.prompt_version, item_id = excluded.item_id, "
        "faculty_approved = true, approved_by = excluded.approved_by, approved_at = now(), "
        "updated_at = now()",
        (
            item.entity_id,
            l2.EXAM_TYPE,
            l2.weightage(counted["sessions_appeared"], counted["sessions_total"]),
            low,
            high,
            json.dumps(data["templates"]),
            data["difficulty"],
            data["difficulty_reason"] or None,
            json.dumps(counted),
            "layer_l2/v1",
            item.item_id,
            item.decided_by,
        ),
    )


# --- L3 --------------------------------------------------------------------------------------


async def overlay_text(conn: Conn, concept_id: str) -> str:
    found = await record_l2(conn, concept_id)
    if found is None:
        return "(no approved exam overlay)"
    o, counted = found["content"], found["evidence"]
    shapes = "\n".join(f"  - {t['name']}: {t['shape']}" for t in o["templates"]) or "  (none)"
    return (
        f"- Weightage: {str(o['weightage']).upper()}\n"
        f"- Typical difficulty: {o['difficulty'] or 'not set'}\n"
        f"- Questions with it as the main concept: {counted['questions']}\n"
        f"- Question shapes:\n{shapes}"
    )


async def prepare_l3(conn: Conn, concept_id: str) -> Prepared:
    n = await node(conn, concept_id)
    sheet = await factsheet_text(conn, concept_id)
    overlay = await overlay_text(conn, concept_id)
    variables = {
        "concept_id": concept_id,
        "concept_name": n.name,
        "path": n.path,
        "factsheet": sheet,
        "overlay": overlay,
    }
    shown = f"{concept_id}: {n.name}\n{n.path}\n\nFactsheet:\n{sheet}\n\nExam overlay:\n{overlay}"
    source = {"kind": "text", "title": f"L3 sources for {concept_id}", "text": shown}
    return Prepared(Context(variables, source, (f"concept:{concept_id}",)),
                    l3.rules_for(concept_id))  # fmt: skip


OBJECTIVE_FIELDS = ("technical", "student_facing", "bloom", "mastery", "weekly_volume")


async def record_l3(conn: Conn, concept_id: str) -> dict[str, Any] | None:
    rows = await (
        await conn.execute(
            "SELECT technical_statement, student_facing_statement, bloom_level, "
            "mastery_criteria, weekly_volume, approved_by, approved_at FROM learning_objectives "
            "WHERE concept_id = %s AND faculty_approved ORDER BY position",
            (concept_id,),
        )
    ).fetchall()
    if not rows:
        return None
    objectives = [dict(zip(OBJECTIVE_FIELDS, r[:5], strict=True)) for r in rows]
    return {
        "content": {"concept_id": concept_id, "objectives": objectives},
        "evidence": None,
        "approved_by": rows[0][5],
        "approved_at": rows[0][6],
    }


async def apply_l3(conn: Conn, item: Item) -> None:
    if item.state == "rejected" or item.final is None:
        return
    data = parse(l3.Objectives, item)
    await locked(conn, item.entity_id)
    await conn.execute("DELETE FROM learning_objectives WHERE concept_id = %s", (item.entity_id,))
    for i, o in enumerate(data["objectives"]):
        await conn.execute(
            "INSERT INTO learning_objectives (concept_id, technical_statement, "
            "student_facing_statement, bloom_level, mastery_criteria, weekly_volume, position, "
            "prompt_version, item_id, faculty_approved, approved_by, approved_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, true, %s, now())",
            (
                item.entity_id,
                o["technical"],
                o["student_facing"],
                o["bloom"],
                o["mastery"],
                o["weekly_volume"],
                i,
                "layer_l3/v1",
                item.item_id,
                item.decided_by,
            ),
        )


# --- L4 --------------------------------------------------------------------------------------


async def incoming(conn: Conn, concept_id: str) -> list[tuple[str, str, str, str]]:
    """The locked prerequisite edges into a concept: from id, its name, prior tier, reason."""
    rows = await (
        await conn.execute(
            "SELECT e.from_concept_id, n.name, coalesce(e.prior_tier, ''), "
            "coalesce(e.reason, '') FROM concept_edges e "
            "JOIN concept_nodes n ON n.concept_id = e.from_concept_id "
            "WHERE e.to_concept_id = %s AND e.edge_type = 'prerequisite' "
            "AND e.faculty_approved ORDER BY e.from_concept_id",
            (concept_id,),
        )
    ).fetchall()
    return [(str(r[0]), str(r[1]), str(r[2]), str(r[3])) for r in rows]


async def prepare_l4(conn: Conn, concept_id: str) -> Prepared:
    n = await node(conn, concept_id)
    edges = await incoming(conn, concept_id)
    sheet = await factsheet_text(conn, concept_id)
    objectives = await record_l3(conn, concept_id)
    goals = (
        "\n".join(
            f"- {o['technical']} ({o['bloom']})"
            for o in (objectives["content"]["objectives"] if objectives else [])
        )
        or "(none approved)"
    )
    listed = "\n".join(
        f"EDGE: {a} -> {concept_id} | {name} | prior tier {tier or 'none'} | {why}"
        for a, name, tier, why in edges
    )
    variables = {
        "concept_id": concept_id,
        "concept_name": n.name,
        "path": n.path,
        "factsheet": sheet,
        "objectives": goals,
        "edges": listed,
    }
    shown = (
        f"{concept_id}: {n.name}\n{n.path}\n\nLocked prerequisite edges ({len(edges)}):\n"
        f"{listed or '(none)'}\n\nObjectives:\n{goals}"
    )
    source = {"kind": "text", "title": f"L4 sources for {concept_id}", "text": shown}
    context = Context(variables, source, (f"concept:{concept_id}",))
    froms = [a for a, *_ in edges]
    if not edges:
        empty = {"concept_id": concept_id, "edges": [], "missing": []}
        note = flag("no_prerequisites", "the locked graph has no prerequisite edge into this "
                    "concept: staged without a model call")  # fmt: skip
        return Prepared(context, l4.rules_for(concept_id, froms), (note,), empty)
    return Prepared(context, l4.rules_for(concept_id, froms))


async def record_l4(conn: Conn, concept_id: str) -> dict[str, Any] | None:
    review = await (
        await conn.execute(
            "SELECT missing, approved_by, approved_at FROM concept_prerequisite_reviews "
            "WHERE concept_id = %s",
            (concept_id,),
        )
    ).fetchone()
    if review is None:
        return None
    rows = await (
        await conn.execute(
            "SELECT from_concept_id, strength, blocking_weight, rationale FROM concept_edges "
            "WHERE to_concept_id = %s AND edge_type = 'prerequisite' AND faculty_approved "
            "ORDER BY from_concept_id",
            (concept_id,),
        )
    ).fetchall()
    edges = [
        {"from_concept_id": r[0], "strength": r[1], "blocking_weight": r[2], "rationale": r[3]}
        for r in rows
    ]
    return {
        "content": {"concept_id": concept_id, "edges": edges, "missing": review[0]},
        "evidence": None,
        "approved_by": review[1],
        "approved_at": review[2],
    }


async def apply_l4(conn: Conn, item: Item) -> None:
    if item.state == "rejected" or item.final is None:
        return
    data = parse(l4.Prerequisites, item)
    await locked(conn, item.entity_id)
    froms = [a for a, *_ in await incoming(conn, item.entity_id)]
    broken = [v.text() for v in l4.locked_edges(froms)(data)]
    if broken:
        raise ReviewError("; ".join(broken))
    for e in data["edges"]:
        await conn.execute(
            "UPDATE concept_edges SET strength = %s, blocking_weight = %s, rationale = %s "
            "WHERE from_concept_id = %s AND to_concept_id = %s AND edge_type = 'prerequisite'",
            (e["strength"], e["blocking_weight"], e["rationale"], e["from_concept_id"],
             item.entity_id),
        )  # fmt: skip
    await conn.execute(
        "INSERT INTO concept_prerequisite_reviews (concept_id, missing, prompt_version, item_id, "
        "approved_by, approved_at) VALUES (%s, %s, %s, %s, %s, now()) "
        "ON CONFLICT (concept_id) DO UPDATE SET missing = excluded.missing, "
        "prompt_version = excluded.prompt_version, item_id = excluded.item_id, "
        "approved_by = excluded.approved_by, approved_at = now()",
        (
            item.entity_id,
            json.dumps(data["missing"]),
            "layer_l4/v1",
            item.item_id,
            item.decided_by,
        ),
    )


# --- L9 core ---------------------------------------------------------------------------------


async def vocabulary(conn: Conn, subject: str) -> tuple[int, dict[str, str]]:
    """The subject's latest locked vocabulary: its version (0 when none) and its tokens with
    their definitions."""
    row = await (
        await conn.execute(
            "SELECT max(version) FROM vocabulary_locks WHERE subject = %s", (subject,)
        )
    ).fetchone()
    version = int(row[0]) if row and row[0] is not None else 0
    rows = await (
        await conn.execute(
            "SELECT token, definition FROM trigger_vocabulary WHERE subject = %s "
            "AND version = %s ORDER BY token",
            (subject, version),
        )
    ).fetchall()
    return version, {str(r[0]): str(r[1]) for r in rows}


async def prepare_l9(conn: Conn, concept_id: str) -> Prepared:
    n = await node(conn, concept_id)
    counted = await evidence(conn, concept_id)
    blocks = await past_questions(conn, concept_id)
    known = facts(counted)
    sheet = await factsheet_text(conn, concept_id)
    overlay = await overlay_text(conn, concept_id)
    version, tokens = await vocabulary(conn, n.subject)
    listed = (
        f"Locked vocabulary v{version} (use these tokens; a token outside it needs a "
        "vocabulary addition before approval):\n"
        + "\n".join(f"- {t}: {d}" for t, d in tokens.items())
        if version
        else "(not locked yet: name the components in snake_case)"
    )
    variables = {
        "concept_id": concept_id,
        "concept_name": n.name,
        "path": n.path,
        "facts": known,
        "factsheet": sheet,
        "overlay": overlay,
        "questions": "\n\n".join(blocks) or "(no past-paper question is mapped to this concept)",
        "vocabulary": listed,
    }
    shown = (
        f"{concept_id}: {n.name}\n{n.path}\n\nCounted in SQL:\n{known}\n\nExam overlay:\n"
        f"{overlay}\n\nPast-paper questions ({len(blocks)}):\n\n"
        + ("\n\n".join(blocks) or "(none)")
    )
    source = {"kind": "text", "title": f"L9 sources for {concept_id}", "text": shown}
    context = Context(variables, source, (f"concept:{concept_id}",))
    flags = () if blocks else (flag("no_evidence", "no past-paper question is mapped to this "
                                    "concept; templates built from L1 and L2 alone"),)  # fmt: skip
    return Prepared(context, l9.rules_for(concept_id, counted), flags)


TEMPLATE_FIELDS = ("name", "question_type", "difficulty", "prompt_structure", "parameter_slots",
                   "difficulty_calibration", "required_components", "bloom")  # fmt: skip


async def record_l9(conn: Conn, concept_id: str) -> dict[str, Any] | None:
    rows = await (
        await conn.execute(
            "SELECT template_name, question_type, difficulty_label, prompt_stub, "
            "parameter_slots, difficulty_calibration, required_components, bloom_level, "
            "approved_by, approved_at, template_id FROM question_type_templates "
            "WHERE concept_id = %s AND faculty_approved ORDER BY position",
            (concept_id,),
        )
    ).fetchall()
    if not rows:
        return None
    templates = [
        {"template_id": r[10], **dict(zip(TEMPLATE_FIELDS, r[:8], strict=True))} for r in rows
    ]
    return {
        "content": {"concept_id": concept_id, "templates": templates},
        "evidence": None,
        "approved_by": rows[0][8],
        "approved_at": rows[0][9],
    }


async def apply_l9(conn: Conn, item: Item) -> None:
    if item.state == "rejected" or item.final is None:
        return
    data = parse(l9.Templates, item)
    await locked(conn, item.entity_id)
    counted = await evidence(conn, item.entity_id)
    version, tokens = await vocabulary(conn, item.subject)
    rules: tuple[Any, ...] = (l9.covers_types(counted),)
    if version:
        rules += (l9.in_vocabulary(set(tokens), version),)
    broken = [v.text() for rule in rules for v in rule(data)]
    if broken:
        raise ReviewError("; ".join(broken))
    ids = [l9.template_id(item.entity_id, i) for i in range(len(data["templates"]))]
    await conn.execute(
        "DELETE FROM question_type_templates WHERE concept_id = %s AND NOT (template_id = ANY(%s))",
        (item.entity_id, ids),
    )
    for i, t in enumerate(data["templates"]):
        await conn.execute(
            "INSERT INTO question_type_templates (template_id, concept_id, template_type, "
            "template_name, question_type, difficulty_label, prompt_stub, parameter_slots, "
            "difficulty_calibration, required_components, bloom_level, position, "
            "prompt_version, item_id, faculty_approved, approved_by, approved_at) "
            "VALUES (%s, %s, 'single', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, true, %s, "
            "now()) ON CONFLICT (template_id) DO UPDATE SET "
            "template_name = excluded.template_name, question_type = excluded.question_type, "
            "difficulty_label = excluded.difficulty_label, prompt_stub = excluded.prompt_stub, "
            "parameter_slots = excluded.parameter_slots, "
            "difficulty_calibration = excluded.difficulty_calibration, "
            "required_components = excluded.required_components, "
            "bloom_level = excluded.bloom_level, position = excluded.position, "
            "prompt_version = excluded.prompt_version, item_id = excluded.item_id, "
            "faculty_approved = true, approved_by = excluded.approved_by, approved_at = now()",
            (
                ids[i],
                item.entity_id,
                t["name"],
                t["question_type"],
                t["difficulty"],
                t["prompt_structure"],
                json.dumps(t["parameter_slots"]),
                json.dumps(t["difficulty_calibration"]),
                json.dumps(t["required_components"]),
                t["bloom"],
                i,
                "layer_l9/v1",
                item.item_id,
                item.decided_by,
            ),
        )


# --- L5 --------------------------------------------------------------------------------------


KEYED = (
    "FROM questions WHERE primary_concept_id = %s AND NOT fixture "
    "AND status IN ('approved', 'published') AND answer_status <> 'pending'"
)


async def keyed_ids(conn: Conn, concept_id: str) -> set[str]:
    """Every keyed past question with this primary concept: what evidence may cite."""
    rows = await (await conn.execute(f"SELECT question_id {KEYED}", (concept_id,))).fetchall()
    return {str(r[0]) for r in rows}


async def wrong_options(conn: Conn, concept_id: str) -> tuple[list[str], list[str], int]:
    """Doc 10 §3: the real wrong answers, newest paper first. Up to l5.MAX_QUESTIONS keyed
    questions with their ids, options marked right and wrong, and the count of questions left
    out because their answer key is still pending (they cannot show a wrong answer)."""
    questions = await (
        await conn.execute(
            "SELECT question_id, paper_id, section, question_type, question_text, "
            f"correct_answer {KEYED} ORDER BY paper_id DESC, order_in_paper LIMIT %s",
            (concept_id, l5.MAX_QUESTIONS),
        )
    ).fetchall()
    pending = await (
        await conn.execute(
            "SELECT count(*) FROM questions WHERE primary_concept_id = %s AND NOT fixture "
            "AND status IN ('approved', 'published') AND answer_status = 'pending'",
            (concept_id,),
        )
    ).fetchone()
    blocks, ids = [], []
    for q in questions:
        options = await (
            await conn.execute(
                "SELECT option_label, option_text, is_correct FROM question_options "
                "WHERE question_id = %s ORDER BY option_label",
                (q[0],),
            )
        ).fetchall()
        lines = [f"QUESTION {q[0]} ({q[1]}, {q[2] or 'section ?'}, {q[3]}): {q[4]}"]
        lines += [f"  {o[0]}) {o[1]}   [{'correct' if o[2] else 'wrong'}]" for o in options]
        if q[3] != "MCQ":
            lines.append(f"  Correct answer: {q[5]}")
        blocks.append("\n".join(lines))
        ids.append(str(q[0]))
    return blocks, ids, int(pending[0]) if pending else 0


async def templates_text(conn: Conn, concept_id: str) -> str:
    found = await record_l9(conn, concept_id)
    if found is None:
        return "(no approved templates)"
    return "\n".join(
        f"- {t['name']} ({t['question_type']}): components {', '.join(t['required_components'])}"
        for t in found["content"]["templates"]
    )


async def prepare_l5(conn: Conn, concept_id: str) -> Prepared:
    n = await node(conn, concept_id)
    version, tokens = await vocabulary(conn, n.subject)
    if not version:
        raise LayerError(
            409,
            "vocabulary_not_locked",
            f"the {n.subject} trigger vocabulary is not locked; L5 needs it (doc 10 Step 0)",
        )
    blocks, ids, pending = await wrong_options(conn, concept_id)
    sheet = await factsheet_text(conn, concept_id)
    overlay = await overlay_text(conn, concept_id)
    templates = await templates_text(conn, concept_id)
    listed = "\n".join(f"- {t}: {d}" for t, d in tokens.items())
    past = "\n\n".join(blocks) or "(no keyed past-paper question is mapped to this concept)"
    variables = {
        "concept_id": concept_id,
        "concept_name": n.name,
        "path": n.path,
        "factsheet": sheet,
        "overlay": overlay,
        "templates": templates,
        "questions": past,
        "version": str(version),
        "vocabulary": listed,
        "most": str(l5.MAX_PER_CONCEPT),
    }
    shown = (
        f"{concept_id}: {n.name}\n{n.path}\n\nExam overlay:\n{overlay}\n\nTemplates:\n"
        f"{templates}\n\nKeyed past questions ({len(blocks)}; {pending} left out, key "
        f"pending):\n\n{past}"
    )
    source = {"kind": "text", "title": f"L5 sources for {concept_id}", "text": shown}
    context = Context(variables, source, (f"concept:{concept_id}",))
    note = "no keyed past-paper question is mapped to this concept; built from L1 and L2 alone"
    flags = () if blocks else (flag("no_evidence", note),)
    return Prepared(context, l5.rules_for(concept_id, set(tokens), version, set(ids)), flags)


MISCONCEPTION_FIELDS = ("statement", "correct_conception", "why_held", "symptom",
                        "paper_evidence", "remediation", "student_friendly_explanation",
                        "trigger_features", "severity")  # fmt: skip
L5_LINKED = (
    "SELECT m.misconception_id FROM misconceptions m JOIN misconception_concept_links l "
    "USING (misconception_id) WHERE l.concept_id = %s AND NOT m.fixture"
)


async def record_l5(conn: Conn, concept_id: str) -> dict[str, Any] | None:
    rows = await (
        await conn.execute(
            "SELECT m.statement, m.correct_conception, m.why_held, m.symptom, "
            "m.evidence_question_ids, m.remediation, m.student_friendly_explanation, "
            "coalesce((SELECT array_agg(t.token ORDER BY t.token) FROM trigger_features t "
            "WHERE t.misconception_id = m.misconception_id), '{}'), m.severity, "
            "m.approved_by, m.approved_at, m.misconception_id FROM misconceptions m "
            "JOIN misconception_concept_links l USING (misconception_id) "
            "WHERE l.concept_id = %s AND m.faculty_approved AND NOT m.fixture "
            "ORDER BY m.position",
            (concept_id,),
        )
    ).fetchall()
    if not rows:
        return None
    found = [
        {"misconception_id": r[11], **dict(zip(MISCONCEPTION_FIELDS, r[:9], strict=True))}
        for r in rows
    ]
    for m in found:
        m["paper_evidence"] = list(m["paper_evidence"])
        m["trigger_features"] = list(m["trigger_features"])
    return {
        "content": {"concept_id": concept_id, "misconceptions": found},
        "evidence": None,
        "approved_by": rows[0][9],
        "approved_at": rows[0][10],
    }


async def apply_l5(conn: Conn, item: Item) -> None:
    if item.state == "rejected" or item.final is None:
        return
    data = parse(l5.Misconceptions, item)
    await locked(conn, item.entity_id)
    version, tokens = await vocabulary(conn, item.subject)
    if not version:
        raise ReviewError(f"the {item.subject} trigger vocabulary is not locked")
    allowed = await keyed_ids(conn, item.entity_id)
    rules = (l5.in_vocabulary(set(tokens), version), l5.evidence_known(allowed))
    broken = [v.text() for rule in rules for v in rule(data)]
    if broken:
        raise ReviewError("; ".join(broken))
    ids = [l5.misconception_id(item.entity_id, i) for i in range(len(data["misconceptions"]))]
    stale = [
        str(r[0])
        for r in await (await conn.execute(L5_LINKED, (item.entity_id,))).fetchall()
        if str(r[0]) not in ids
    ]
    if stale:
        await conn.execute("DELETE FROM trigger_features WHERE misconception_id = ANY(%s)",
                           (stale,))  # fmt: skip
        await conn.execute(
            "DELETE FROM misconception_concept_links WHERE misconception_id = ANY(%s)", (stale,)
        )
        await conn.execute("DELETE FROM misconceptions WHERE misconception_id = ANY(%s)",
                           (stale,))  # fmt: skip
    for i, m in enumerate(data["misconceptions"]):
        await conn.execute(
            "INSERT INTO misconceptions (misconception_id, statement, correct_conception, "
            "why_held, symptom, paper_evidence, evidence_question_ids, remediation, "
            "student_friendly_explanation, severity, severity_basis, scope, position, "
            "prompt_version, item_id, faculty_approved, approved_by, approved_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'estimated', 'single', %s, %s, %s, "
            "true, %s, now()) ON CONFLICT (misconception_id) DO UPDATE SET "
            "statement = excluded.statement, correct_conception = excluded.correct_conception, "
            "why_held = excluded.why_held, symptom = excluded.symptom, "
            "paper_evidence = excluded.paper_evidence, "
            "evidence_question_ids = excluded.evidence_question_ids, "
            "remediation = excluded.remediation, "
            "student_friendly_explanation = excluded.student_friendly_explanation, "
            "severity = excluded.severity, severity_basis = excluded.severity_basis, "
            "position = excluded.position, prompt_version = excluded.prompt_version, "
            "item_id = excluded.item_id, faculty_approved = true, "
            "approved_by = excluded.approved_by, approved_at = now()",
            (
                ids[i],
                m["statement"],
                m["correct_conception"],
                m["why_held"],
                m["symptom"],
                ", ".join(m["paper_evidence"]) or None,
                m["paper_evidence"],
                m["remediation"],
                m["student_friendly_explanation"],
                m["severity"],
                i,
                "layer_l5/v1",
                item.item_id,
                item.decided_by,
            ),
        )
        await conn.execute(
            "INSERT INTO misconception_concept_links (misconception_id, concept_id) "
            "VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (ids[i], item.entity_id),
        )
        await conn.execute("DELETE FROM trigger_features WHERE misconception_id = %s", (ids[i],))
        for token in m["trigger_features"]:
            await conn.execute(
                "INSERT INTO trigger_features (misconception_id, token, source_concept_id) "
                "VALUES (%s, %s, %s)",
                (ids[i], token, item.entity_id),
            )


SPECS: dict[str, Spec] = {
    "L1": Spec(
        l1.LAYER, l1.KIND, l1.ENTITY, "reason", l1.Factsheet, None,  # Gemini 3.8 Flash (doc 06)
        "SELECT concept_id FROM concept_factsheets WHERE faculty_approved "
        "AND concept_id = ANY(%s)",
        prepare_l1, record_l1, checked(l1.Factsheet, l1.rules_for), apply_l1,
    ),
    "L2": Spec(
        l2.LAYER, l2.KIND, l2.ENTITY, "reason", l2.Overlay, "L1",  # 3.8 Flash (doc 07 §2)
        "SELECT concept_id FROM exam_overlays WHERE faculty_approved "
        "AND exam_type = 'jee_mains' AND concept_id = ANY(%s)",  # l2.EXAM_TYPE
        prepare_l2, record_l2, checked(l2.Overlay, l2.edit_rules_for), apply_l2,
    ),
    "L3": Spec(
        l3.LAYER, l3.KIND, l3.ENTITY, "fill", l3.Objectives, "L2",  # Flash-Lite (doc 08 §2)
        "SELECT DISTINCT concept_id FROM learning_objectives WHERE faculty_approved "
        "AND concept_id = ANY(%s)",
        prepare_l3, record_l3, checked(l3.Objectives, l3.rules_for), apply_l3,
    ),
    "L4": Spec(
        l4.LAYER, l4.KIND, l4.ENTITY, "reason", l4.Prerequisites, "L3",  # 3.8 Flash (doc 09)
        "SELECT concept_id FROM concept_prerequisite_reviews WHERE concept_id = ANY(%s)",
        prepare_l4, record_l4, checked(l4.Prerequisites, l4.edit_rules_for), apply_l4,
    ),
    "L9": Spec(
        l9.LAYER, l9.KIND, l9.ENTITY, "reason", l9.Templates, "L4",  # 3.8 Flash (doc 13 §2)
        "SELECT DISTINCT concept_id FROM question_type_templates WHERE faculty_approved "
        "AND concept_id = ANY(%s)",
        prepare_l9, record_l9, checked(l9.Templates, l9.rules_for), apply_l9,
    ),
    "L5": Spec(
        l5.LAYER, l5.KIND, l5.ENTITY, "reason", l5.Misconceptions, "L9",  # 3.8 Flash (doc 10 §2)
        "SELECT DISTINCT l.concept_id FROM misconception_concept_links l "
        "JOIN misconceptions m USING (misconception_id) WHERE m.faculty_approved "
        "AND NOT m.fixture AND l.concept_id = ANY(%s)",
        prepare_l5, record_l5, checked(l5.Misconceptions, l5.rules_for), apply_l5,
    ),
}  # fmt: skip

LAYER_KINDS = {s.kind: ReviewKind(s.kind, s.validate, s.apply) for s in SPECS.values()}
