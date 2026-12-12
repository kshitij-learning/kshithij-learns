"""What L6+7, L8 and the L1 back-links read, check and write (B24, B25; baseline v0.40).

Registered into `specs.SPECS` by `specs` itself. The earlier layers' records are read through
`specs`, imported where used: `specs` imports this module, so this one may not import it at
the top. Each runs after L5 is approved for the concept, from approved records only; nothing
here is visible to students until a release is published (§8).
"""

import json
from typing import Any

from kshitij.build.contract import Context
from kshitij.layers import l1b, l8, l67, verify
from kshitij.layers.base import Prepared, Spec, checked, flag, locked, node, parse
from kshitij.review.model import Conn, Item, ReviewError


def _specs() -> Any:
    from kshitij.layers import specs

    return specs


async def misconceptions(conn: Conn, concept_id: str) -> list[dict[str, Any]]:
    found = await _specs().record_l5(conn, concept_id)
    return list(found["content"]["misconceptions"]) if found else []


def misconceptions_text(found: list[dict[str, Any]]) -> str:
    return (
        "\n\n".join(
            f"MISCONCEPTION {m['misconception_id']} (severity {m['severity']}; triggers "
            f"{', '.join(m['trigger_features'])})\n  wrong belief: {m['statement']}\n"
            f"  correct: {m['correct_conception']}\n  why held: {m['why_held']}\n"
            f"  symptom: {m['symptom']}"
            for m in found
        )
        or "(none approved)"
    )


# --- L6+7 ------------------------------------------------------------------------------------


async def templates(conn: Conn, concept_id: str) -> list[dict[str, Any]]:
    found = await _specs().record_l9(conn, concept_id)
    return list(found["content"]["templates"]) if found else []


async def eligible(conn: Conn, concept_id: str) -> dict[l67.Pair, set[str]]:
    """Doc 11's trigger filter, in SQL terms: a misconception and a template pair up when the
    misconception's trigger tokens and the template's required components share a token."""
    found = await misconceptions(conn, concept_id)
    shapes = await templates(conn, concept_id)
    pairs: dict[l67.Pair, set[str]] = {}
    for m in found:
        for t in shapes:
            shared = set(m["trigger_features"]) & set(t["required_components"])
            if shared:
                pairs[(m["misconception_id"], t["template_id"])] = shared
    return pairs


async def prepare_l6(conn: Conn, concept_id: str) -> Prepared:
    n = await node(conn, concept_id)
    found = await misconceptions(conn, concept_id)
    shapes = await templates(conn, concept_id)
    pairs = await eligible(conn, concept_id)
    severity = {m["misconception_id"]: m["severity"] for m in found}
    known = {t["template_id"]: t["parameter_slots"] for t in shapes}
    listed = "\n".join(
        f"PAIR: {m} x {t} | shared tokens: {', '.join(sorted(s))} | suggested priority: "
        f"{'HIGH' if severity[m] in ('Critical', 'High') else 'LOW'}"
        for (m, t), s in sorted(pairs.items())
    )
    shown_templates = (
        "\n\n".join(
            f"TEMPLATE {t['template_id']}: {t['name']} ({t['question_type']})\n"
            f"  structure: {t['prompt_structure']}\n  slots: "
            + ", ".join(f"[PARAM_{s}]" for s in t["parameter_slots"])
            + f"\n  components: {', '.join(t['required_components'])}"
            for t in shapes
        )
        or "(none approved)"
    )
    variables = {
        "concept_id": concept_id,
        "concept_name": n.name,
        "path": n.path,
        "misconceptions": misconceptions_text(found),
        "templates": shown_templates,
        "pairs": listed,
    }
    shown = (
        f"{concept_id}: {n.name}\n{n.path}\n\nEligible pairs ({len(pairs)}):\n"
        f"{listed or '(none)'}\n\n{shown_templates}\n\n{misconceptions_text(found)}"
    )
    source = {"kind": "text", "title": f"L6+7 sources for {concept_id}", "text": shown}
    context = Context(variables, source, (f"concept:{concept_id}",))
    rules = l67.rules_for(concept_id, pairs, known)
    if not pairs:
        note = flag("no_eligible_pairs", "no approved misconception shares a trigger token with "
                    "an approved template: staged without a model call")  # fmt: skip
        empty = {"concept_id": concept_id, "distractors": []}
        return Prepared(context, rules, (note,), empty)
    return Prepared(context, rules)


DISTRACTOR_FIELDS = ("misconception_id", "question_type_id", "trigger_condition",
                     "wrong_reasoning_chain", "how_it_catches", "fix_cue", "param_defaults",
                     "report_display_priority")  # fmt: skip


async def record_l6(conn: Conn, concept_id: str) -> dict[str, Any] | None:
    rows = await (
        await conn.execute(
            "SELECT misconception_id, question_type_id, trigger_condition, "
            "wrong_reasoning_chain_template, how_it_catches, fix_cue, param_defaults, "
            "report_display_priority, approved_by, approved_at, template_id "
            "FROM distractor_templates WHERE concept_id = %s AND faculty_approved "
            "ORDER BY position",
            (concept_id,),
        )
    ).fetchall()
    approved = await (
        await conn.execute(
            "SELECT 1 FROM layer_status WHERE scope_type = 'node' AND scope_id = %s "
            "AND layer = %s AND state = 'approved'",
            (concept_id, l67.LAYER),
        )
    ).fetchone()
    if not rows and approved is None:
        return None
    found = []
    for r in rows:
        d = {"template_id": r[10], **dict(zip(DISTRACTOR_FIELDS, r[:8], strict=True))}
        d["param_defaults"] = [{"slot": k, "value": v} for k, v in (r[6] or {}).items()]
        found.append(d)
    return {
        "content": {"concept_id": concept_id, "distractors": found},
        "evidence": None,
        "approved_by": rows[0][8] if rows else None,
        "approved_at": rows[0][9] if rows else None,
    }


async def apply_l6(conn: Conn, item: Item) -> None:
    if item.state == "rejected" or item.final is None:
        return
    data = parse(l67.Distractors, item)
    await locked(conn, item.entity_id)
    pairs = await eligible(conn, item.entity_id)
    known = {t["template_id"]: t["parameter_slots"] for t in await templates(conn, item.entity_id)}
    rules = (l67.pairs(pairs), l67.triggers(pairs), l67.slots(known))
    broken = [v.text() for rule in rules for v in rule(data)]
    if broken:
        raise ReviewError("; ".join(broken))
    ids = [l67.template_id(item.entity_id, i) for i in range(len(data["distractors"]))]
    used = await (
        await conn.execute(
            "SELECT DISTINCT distractor_template_id FROM option_diagnoses "
            "WHERE distractor_template_id IN (SELECT template_id FROM distractor_templates "
            "WHERE concept_id = %s AND NOT (template_id = ANY(%s)))",
            (item.entity_id, ids),
        )
    ).fetchall()
    if used:
        raise ReviewError(
            "matched wrong options use "
            + ", ".join(str(r[0]) for r in used)
            + "; keep those templates, or re-match those questions first"
        )
    await conn.execute(
        "DELETE FROM distractor_templates WHERE concept_id = %s AND NOT (template_id = ANY(%s))",
        (item.entity_id, ids),
    )
    for i, d in enumerate(data["distractors"]):
        await conn.execute(
            "INSERT INTO distractor_templates (template_id, misconception_id, question_type_id, "
            "trigger_condition, wrong_reasoning_chain_template, how_it_catches, param_defaults, "
            "report_display_priority, staged, faculty_approved, concept_id, fix_cue, position, "
            "prompt_version, item_id, approved_by, approved_at) VALUES (%s, %s, %s, %s, %s, %s, "
            "%s, %s, false, true, %s, %s, %s, %s, %s, %s, now()) ON CONFLICT (template_id) DO "
            "UPDATE SET misconception_id = excluded.misconception_id, "
            "question_type_id = excluded.question_type_id, "
            "trigger_condition = excluded.trigger_condition, "
            "wrong_reasoning_chain_template = excluded.wrong_reasoning_chain_template, "
            "how_it_catches = excluded.how_it_catches, param_defaults = excluded.param_defaults, "
            "report_display_priority = excluded.report_display_priority, staged = false, "
            "faculty_approved = true, fix_cue = excluded.fix_cue, position = excluded.position, "
            "prompt_version = excluded.prompt_version, item_id = excluded.item_id, "
            "approved_by = excluded.approved_by, approved_at = now()",
            (
                ids[i],
                d["misconception_id"],
                d["question_type_id"],
                json.dumps(d["trigger_condition"]),
                d["wrong_reasoning_chain"],
                d["how_it_catches"],
                json.dumps({p["slot"]: p["value"] for p in d["param_defaults"]}),
                d["report_display_priority"],
                item.entity_id,
                d["fix_cue"],
                i,
                CARD_SPECS["L6"].prompt_version,  # the version that wrote it (v0.44: v2)
                item.item_id,
                item.decided_by,
            ),
        )
    # L9 finalisation (doc 00 §4 step 10): each template's wrong options come from these.
    for template_id in known:
        sources = [ids[i] for i, d in enumerate(data["distractors"])
                   if d["question_type_id"] == template_id]  # fmt: skip
        await conn.execute(
            "UPDATE question_type_templates SET wrong_option_sources = %s WHERE template_id = %s",
            (json.dumps({"distractor_templates": sources}), template_id),
        )


# --- L8 --------------------------------------------------------------------------------------


async def prepare_l8(conn: Conn, concept_id: str) -> Prepared:
    n = await node(conn, concept_id)
    found = await misconceptions(conn, concept_id)
    ids = [m["misconception_id"] for m in found]
    variables = {
        "concept_id": concept_id,
        "concept_name": n.name,
        "path": n.path,
        "misconceptions": misconceptions_text(found),
        "ids": ", ".join(ids),
    }
    shown = f"{concept_id}: {n.name}\n{n.path}\n\n{misconceptions_text(found)}"
    source = {"kind": "text", "title": f"L8 sources for {concept_id}", "text": shown}
    context = Context(variables, source, (f"concept:{concept_id}",))
    return Prepared(context, l8.rules_for(concept_id, ids))


async def record_l8(conn: Conn, concept_id: str) -> dict[str, Any] | None:
    rows = await (
        await conn.execute(
            "SELECT p.misconception_id, p.diagnostic_probe, p.options, p.correct_label, "
            "p.misconception_label, p.practice_probe, p.practice_answer, p.approved_by, "
            "p.approved_at, p.probe_id, p.key_check FROM diagnostic_probes p "
            "JOIN misconception_concept_links l USING (misconception_id) "
            "WHERE l.concept_id = %s AND p.faculty_approved AND NOT p.fixture "
            "ORDER BY p.position",
            (concept_id,),
        )
    ).fetchall()
    if not rows:
        return None
    probes = [
        {
            "probe_id": r[9],
            "misconception_id": r[0],
            "stem": r[1],
            "options": r[2],
            "correct_label": r[3],
            "misconception_label": r[4],
            "practice_problem": r[5],
            "practice_answer": r[6],
            "key_check": r[10],
        }
        for r in rows
    ]
    return {
        "content": {"concept_id": concept_id, "probes": probes},
        "evidence": None,
        "approved_by": rows[0][7],
        "approved_at": rows[0][8],
    }


async def apply_l8(conn: Conn, item: Item) -> None:
    if item.state == "rejected" or item.final is None:
        return
    data = parse(l8.Probes, item)
    await locked(conn, item.entity_id)
    ids = [m["misconception_id"] for m in await misconceptions(conn, item.entity_id)]
    broken = [v.text() for v in l8.covers(ids)(data)]
    broken += await verify.blocked(conn, item.item_id, item.draft, data)
    if broken:
        raise ReviewError("; ".join(broken))
    checks = await (
        await conn.execute(
            "SELECT position, part, agrees, solved FROM probe_key_checks WHERE item_id = %s",
            (item.item_id,),
        )
    ).fetchall()
    for i, p in enumerate(data["probes"]):
        changed = i >= len(item.draft["probes"]) or item.draft["probes"][i] != p
        mine = {str(c[1]): {"agrees": c[2], "solved": c[3]} for c in checks if c[0] == i}
        check = {"faculty_changed": changed, **mine}
        options = json.dumps(p["options"])
        updated = await (
            await conn.execute(
                "UPDATE diagnostic_probes SET diagnostic_probe = %s, practice_probe = %s, "
                "options = %s, correct_label = %s, misconception_label = %s, "
                "practice_answer = %s, key_check = %s, position = %s, prompt_version = %s, "
                "item_id = %s, faculty_approved = true, approved_by = %s, approved_at = now() "
                "WHERE misconception_id = %s AND NOT fixture RETURNING probe_id",
                (
                    p["stem"],
                    p["practice_problem"],
                    options,
                    p["correct_label"],
                    p["misconception_label"],
                    p["practice_answer"],
                    json.dumps(check),
                    i,
                    "layer_l8/v1",
                    item.item_id,
                    item.decided_by,
                    p["misconception_id"],
                ),
            )
        ).fetchone()
        if updated is None:  # the probe id stays stable across re-approvals: cards cite it
            await conn.execute(
                "INSERT INTO diagnostic_probes (misconception_id, diagnostic_probe, "
                "practice_probe, options, correct_label, misconception_label, practice_answer, "
                "key_check, position, prompt_version, item_id, faculty_approved, approved_by, "
                "approved_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, true, %s, "
                "now())",
                (p["misconception_id"], p["stem"], p["practice_problem"], options,
                 p["correct_label"], p["misconception_label"], p["practice_answer"],
                 json.dumps(check), i, "layer_l8/v1", item.item_id, item.decided_by),
            )  # fmt: skip


# --- L1 back-links ---------------------------------------------------------------------------


async def steps(conn: Conn, concept_id: str) -> list[dict[str, Any]]:
    found = await _specs().record_l1(conn, concept_id)
    return list(found["content"]["solution_path"]) if found else []


async def prepare_l1b(conn: Conn, concept_id: str) -> Prepared:
    n = await node(conn, concept_id)
    path = await steps(conn, concept_id)
    found = await misconceptions(conn, concept_id)
    listed = "\n".join(f"STEP {s['id']} (after {s['parent'] or 'start'}): {s['action']}"
                       for s in path)  # fmt: skip
    variables = {
        "concept_id": concept_id,
        "concept_name": n.name,
        "path": n.path,
        "steps": listed or "(no approved solution path)",
        "misconceptions": misconceptions_text(found),
    }
    shown = f"{concept_id}: {n.name}\n{n.path}\n\n{listed}\n\n{misconceptions_text(found)}"
    source = {"kind": "text", "title": f"L1 back-link sources for {concept_id}", "text": shown}
    context = Context(variables, source, (f"concept:{concept_id}",))
    ids = [m["misconception_id"] for m in found]
    return Prepared(context, l1b.rules_for(concept_id, [s["id"] for s in path], ids))


async def record_l1b(conn: Conn, concept_id: str) -> dict[str, Any] | None:
    path = await steps(conn, concept_id)
    branches = [{"step_id": s["id"], "misconception_ids": s["wrong_branches"]}
                for s in path if s.get("wrong_branches")]  # fmt: skip
    if not branches:
        return None
    sheet = await _specs().record_l1(conn, concept_id)
    assert sheet is not None  # noqa: S101 - steps came from it
    return {
        "content": {"concept_id": concept_id, "branches": branches},
        "evidence": None,
        "approved_by": sheet["approved_by"],
        "approved_at": sheet["approved_at"],
    }


async def apply_l1b(conn: Conn, item: Item) -> None:
    if item.state == "rejected" or item.final is None:
        return
    data = parse(l1b.BackLinks, item)
    path = await steps(conn, item.entity_id)
    ids = [m["misconception_id"] for m in await misconceptions(conn, item.entity_id)]
    broken = [v.text() for v in l1b.known([s["id"] for s in path], ids)(data)]
    if broken or not path:
        raise ReviewError("; ".join(broken) or "the concept has no approved factsheet")
    placed = {b["step_id"]: b["misconception_ids"] for b in data["branches"]}
    for s in path:
        s["wrong_branches"] = placed.get(s["id"], [])
    await conn.execute(
        "UPDATE concept_factsheets SET solution_path_tree = %s, updated_at = now() "
        "WHERE concept_id = %s",
        (json.dumps(path), item.entity_id),
    )


# Per-call model timeout for these layers (v0.41, owner's choice on 11 Dec, as edges in v0.35).
LONG = 150.0

CARD_SPECS: dict[str, Spec] = {
    "L6": Spec(
        l67.LAYER, l67.KIND, l67.ENTITY, "fill", l67.Distractors, "L5",  # Flash-Lite (doc 11)
        "SELECT scope_id FROM layer_status WHERE scope_type = 'node' AND layer = 'L6' "
        "AND state = 'approved' AND scope_id = ANY(%s)",
        prepare_l6, record_l6, checked(l67.Distractors, l67.rules_for), apply_l6, LONG,
        version="v2",  # defaults are bare values (v0.44: hyperbola wrote a sentence, 3 runs)
    ),
    "L8": Spec(
        # The reason tier (v0.42, owner's choice 11 Dec): Flash-Lite's keys failed the solve on
        # 6 of 7 Conic Sections concepts (225 for 81, 20 for 2*sqrt(101)).
        l8.LAYER, l8.KIND, l8.ENTITY, "reason", l8.Probes, "L5",
        "SELECT DISTINCT l.concept_id FROM misconception_concept_links l "
        "JOIN diagnostic_probes p USING (misconception_id) WHERE p.faculty_approved "
        "AND NOT p.fixture AND l.concept_id = ANY(%s)",
        prepare_l8, record_l8, checked(l8.Probes, l8.rules_for), apply_l8, LONG,
    ),
    "L1B": Spec(
        l1b.LAYER, l1b.KIND, l1b.ENTITY, "fill", l1b.BackLinks, "L5",  # Flash-Lite
        "SELECT scope_id FROM layer_status WHERE scope_type = 'node' AND layer = 'L1B' "
        "AND state = 'approved' AND scope_id = ANY(%s)",
        prepare_l1b, record_l1b, checked(l1b.BackLinks, l1b.rules_for), apply_l1b, LONG,
    ),
}  # fmt: skip
