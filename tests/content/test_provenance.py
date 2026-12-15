"""The provenance backfill (v0.48) on a real database: it logs a card_compile decision per card
of a version compiled before compile logged them, and a bakeoff_promote decision per promoted
arm; it writes nothing but decision_log, and a second run adds nothing."""

import asyncio
from typing import Any

import psycopg
from psycopg import AsyncConnection

from kshitij.content import fixture, provenance
from tests.content.test_fixture_integration import VERSION, db, rows

__all__ = ["db"]

TABLES = (
    "diagnostic_cards", "questions", "question_options", "misconceptions", "diagnostic_probes",
    "content_versions", "review_items", "eval.l5_bakeoff", "eval.l5_bakeoff_runs",
)  # fmt: skip


def counts(url: str) -> dict[str, Any]:
    return {t: rows(url, f"SELECT count(*), md5(string_agg(x::text, '' ORDER BY x::text)) "  # noqa: S608
                    f"FROM {t} x")[0] for t in TABLES}  # fmt: skip


def bakeoff(url: str, concept: str) -> None:
    """A promoted run on `concept` (chosen arm A, author) and one never promoted."""
    with psycopg.connect(url, autocommit=True) as conn:
        item = conn.execute(
            "INSERT INTO review_items (kind, subject, entity_type, entity_id, draft, state, "
            "final, submitted_by, decided_by, decided_at) VALUES ('l5_bakeoff', 'Mathematics', "
            "'l5_bakeoff', %s, '{}', 'approved', '{}', 'system', 'faculty-1', now()) "
            "RETURNING item_id",
            (f"R1/{concept}/A",),
        ).fetchone()
        assert item is not None
        for run, promoted in (("R1", True), ("R2", False)):
            conn.execute(
                "INSERT INTO eval.l5_bakeoff_runs (run_id, subject, scope_id, concepts, rule, "
                "started_by, chosen_tier, promoted_at) VALUES (%s, 'Mathematics', %s, %s, "
                "'rule', 'ops-1', 'author', CASE WHEN %s THEN now() END)",
                (run, concept, [concept], promoted),
            )
            for label, tier in (("A", "author"), ("B", "reason")):
                conn.execute(
                    "INSERT INTO eval.l5_bakeoff (run_id, concept_id, label, tier, status, "
                    "payload, attempts, cost_usd, item_id) VALUES (%s, %s, %s, %s, 'staged', "
                    "'{}', 1, 0.01, %s)",
                    (run, concept, label, tier, item[0] if (run, label) == ("R1", "A") else None),
                )


def test_the_backfill_logs_each_card_and_promoted_arm_once_and_nothing_else(db: str) -> None:
    with psycopg.connect(db, autocommit=True) as conn:
        fixture.load(conn, fixture.read_spec(), "admin-1")
    cards = rows(db, "SELECT card_id::text, question_id, card_type, concept_id, probe_id "
                 "FROM diagnostic_cards WHERE content_version = %s", VERSION)  # fmt: skip
    concept = sorted({c[3] for c in cards})[0]
    bakeoff(db, concept)
    before = counts(db)

    async def run() -> dict[str, Any]:
        async with await AsyncConnection.connect(db) as conn, conn.transaction():
            return await provenance.backfill(conn, VERSION)

    first, second = asyncio.run(run()), asyncio.run(run())

    assert first == {"version": VERSION, "cards": len(cards),
                     "card_compile_added": len(cards), "bakeoff_promote_added": 1}  # fmt: skip
    assert second == {**first, "card_compile_added": 0, "bakeoff_promote_added": 0}
    assert counts(db) == before  # only decision_log was written
    logged = dict(rows(db, "SELECT entity_id, inputs_ref FROM decision_log WHERE kind = "
                       "'card_compile'"))  # fmt: skip
    assert set(logged) == {c[0] for c in cards}
    for card_id, qid, card_type, cid, probe_id in cards:
        refs = logged[card_id]
        assert f"content_versions:{VERSION}" in refs
        if card_type != "concept_fallback":
            assert f"questions:{qid}" in refs
        if card_type == "misconception":
            assert {f"misconceptions:{cid}", f"distractor_templates:{cid}"} <= set(refs)
        if probe_id is not None:
            assert f"diagnostic_probes:{cid}" in refs
    assert rows(db, "SELECT entity_type, entity_id, inputs_ref, alternatives FROM decision_log "
                "WHERE kind = 'bakeoff_promote'") == [
        ("misconceptions", concept, [f"l5_bakeoff:{concept}"],
         {"run_id": "R1", "label": "A", "tier": "author"})
    ]  # fmt: skip


def test_card_inputs_per_card_type() -> None:
    v, q, c = "v1", "Q1", "MAT.X"
    assert provenance.card_inputs(v, q, 7, "misconception", c, 2) == (
        "questions:Q1", "misconceptions:MAT.X", "distractor_templates:MAT.X",
        "diagnostic_probes:MAT.X", "diagnostic_probes:MAT.X#2", "content_versions:v1",
    )  # fmt: skip
    assert provenance.card_inputs(v, q, 7, "execution_slip", c, None) == (
        "questions:Q1", "content_versions:v1",
    )  # fmt: skip
    numeric = provenance.card_inputs(v, q, None, "concept_fallback", c, None)
    assert numeric == ("concept_factsheet:MAT.X", "concept_factsheets:MAT.X",
                       "misconceptions:MAT.X", "content_versions:v1")  # fmt: skip
    assert provenance.card_inputs(v, q, 7, "concept_fallback", c, 0)[0] == "questions:Q1"
