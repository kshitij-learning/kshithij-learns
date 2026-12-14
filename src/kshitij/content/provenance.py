"""Where a card comes from, in the decision log (baseline §9.2; v0.48).

Approved 14 Dec 2026 (Demo 2 follow-up). `explain` on `diagnostic_cards:<card_id>` should reach
every record the card is built from, with the model calls that produced each one and their cost:

- **Compile** logs one `card_compile` decision per card, in the compile's own transaction (a
  rolled-back compile logs nothing). Its `inputs_ref` names the records the card is built from:
  `card_inputs` below.
- **Bake-off promote** logs one `bakeoff_promote` decision on `misconceptions:<concept>` that
  points at `l5_bakeoff:<concept>`, where every bake-off call on the concept is charged (both
  arms, every run: decided with the owner 15 Dec 2026). The run, arm and tier it chose are in
  the decision's `alternatives`.
- **Backfill:** `python -m kshitij.content.provenance backfill VERSION` adds both for a version
  compiled or promoted before this existed. It only appends to the decision log, never touches
  content, and skips what is already logged, so running it twice adds nothing.

The chain stops at these records: a layer's own inputs (L5 resting on L1 to L4) are not followed.
"""

import argparse
import asyncio
import json
import os
from typing import Any

from psycopg import AsyncConnection

from kshitij.llm.ledger import Decision, insert_decision
from kshitij.review.model import Conn

COMPILE = "card_compile"
PROMOTE = "bakeoff_promote"
CARDS = "diagnostic_cards"


def card_inputs(
    version: str,
    question_id: str,
    option_id: int | None,
    card_type: str,
    concept_id: str,
    probe_position: int | None,
) -> tuple[str, ...]:
    """The records one card is built from, as `<entity_type>:<id>` refs."""
    match = (f"questions:{question_id}",)
    release = (f"content_versions:{version}",)
    probe = (
        (f"diagnostic_probes:{concept_id}", f"diagnostic_probes:{concept_id}#{probe_position}")
        if probe_position is not None
        else ()
    )
    if card_type == "misconception":
        built = (f"misconceptions:{concept_id}", f"distractor_templates:{concept_id}")
        return (*match, *built, *probe, *release)
    if card_type == "execution_slip":
        return match + release
    # concept_fallback: the solution path (L1), its back-links (L1B), the top misconceptions
    # (L5) and their probe (L8); an unmapped option also rests on the question's match.
    return (
        (match if option_id is not None else ())
        + (f"concept_factsheet:{concept_id}", f"concept_factsheets:{concept_id}")
        + (f"misconceptions:{concept_id}",)
        + probe
        + release
    )


def compile_decision(card_id: str, inputs: tuple[str, ...], card_type: str, by: str) -> Decision:
    """Compile assembles without a model call, so the actor is the system; `by` is who asked."""
    return Decision(
        kind=COMPILE,
        entity_type=CARDS,
        entity_id=card_id,
        outcome="compiled",
        actor="system",
        reason=f"{card_type} card, compiled by {by}",
        inputs_ref=inputs,
    )


def promote_decision(run_id: str, concept_id: str, label: str, tier: str) -> Decision:
    return Decision(
        kind=PROMOTE,
        entity_type="misconceptions",
        entity_id=concept_id,
        outcome="staged",
        actor="system",
        reason=f"from bake-off {run_id}, arm {label} ({tier})",
        # Both arms' calls of every run on the concept are charged to `l5_bakeoff:<concept>`
        # (B23); explain counts the whole bake-off as the cost of the concept's L5 (v0.48).
        inputs_ref=(f"l5_bakeoff:{concept_id}",),
        alternatives={"run_id": run_id, "label": label, "tier": tier},
    )


async def probe_positions(conn: Conn, probe_ids: list[int]) -> dict[int, int]:
    rows = await (
        await conn.execute(
            "SELECT probe_id, position FROM diagnostic_probes WHERE probe_id = ANY(%s) "
            "AND position IS NOT NULL",
            (probe_ids,),
        )
    ).fetchall()
    return {int(r[0]): int(r[1]) for r in rows}


async def backfill(conn: Conn, version: str) -> dict[str, Any]:
    """Log what compile and promote would have logged for `version`, skipping what is there.
    Writes only to decision_log."""
    cards = await (
        await conn.execute(
            "SELECT card_id::text, question_id, option_id, card_type, concept_id, probe_id "
            "FROM diagnostic_cards WHERE content_version = %s ORDER BY question_id, option_id",
            (version,),
        )
    ).fetchall()
    logged = {
        str(r[0])
        for r in await (
            await conn.execute(
                "SELECT entity_id FROM decision_log WHERE kind = %s AND entity_type = %s "
                "AND entity_id = ANY(%s)",
                (COMPILE, CARDS, [str(c[0]) for c in cards]),
            )
        ).fetchall()
    }
    positions = await probe_positions(conn, [int(c[5]) for c in cards if c[5] is not None])
    compiled = 0
    for card_id, qid, option_id, card_type, concept_id, probe_id in cards:
        if card_id in logged:
            continue
        inputs = card_inputs(
            version, qid, option_id, card_type, concept_id,
            positions.get(int(probe_id)) if probe_id is not None else None,
        )  # fmt: skip
        await insert_decision(conn, compile_decision(card_id, inputs, card_type, "backfill"))
        compiled += 1
    concepts = sorted({str(c[4]) for c in cards})
    arms = await (
        await conn.execute(
            # The arms promote staged: the chosen tier, passed its checks, not rejected blind.
            "SELECT b.run_id, b.concept_id, b.label, b.tier FROM eval.l5_bakeoff b "
            "JOIN eval.l5_bakeoff_runs r USING (run_id) "
            "LEFT JOIN review_items i ON i.item_id = b.item_id "
            "WHERE r.promoted_at IS NOT NULL AND r.voided_at IS NULL AND b.tier = r.chosen_tier "
            "AND b.status = 'staged' AND i.state IS DISTINCT FROM 'rejected' "
            "AND i.final IS NOT NULL AND b.concept_id = ANY(%s) "
            "ORDER BY b.run_id, b.concept_id",
            (concepts,),
        )
    ).fetchall()
    promoted_runs = {
        (str(r[0]), str(r[1]))
        for r in await (
            await conn.execute(
                "SELECT entity_id, alternatives->>'run_id' FROM decision_log WHERE kind = %s "
                "AND entity_type = 'misconceptions' AND entity_id = ANY(%s)",
                (PROMOTE, concepts),
            )
        ).fetchall()
    }
    promoted = 0
    for run_id, concept_id, label, tier in arms:
        if (str(concept_id), str(run_id)) in promoted_runs:
            continue
        decision = promote_decision(str(run_id), str(concept_id), str(label), str(tier))
        await insert_decision(conn, decision)
        promoted += 1
    return {
        "version": version,
        "cards": len(cards),
        "card_compile_added": compiled,
        "bakeoff_promote_added": promoted,
    }


async def _run(url: str, version: str) -> dict[str, Any]:  # pragma: no cover - the job's entry
    async with await AsyncConnection.connect(url) as conn, conn.transaction():
        return await backfill(conn, version)


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - the admin job's entry
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["backfill"])
    parser.add_argument("version")
    args = parser.parse_args(argv)
    found = asyncio.run(_run(os.environ["DATABASE_URL"], args.version))
    print(json.dumps({"provenance": found}))
    return 0 if found["cards"] else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
