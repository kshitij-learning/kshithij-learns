"""B21 over HTTP on a real database, on the fake model: L2, L3 and L4 for every locked
concept under a node, in §6.1's order. Each layer waits for the previous one to be approved;
L2's counts and weightage come from SQL (S1) and a concept with no mapped question is staged
without a call; L3 is replaced as a set; L4 annotates only the locked edges and a concept
with none is staged without a call; faculty edits pass the same rules; students never read
a draft."""

from typing import Any

import psycopg
from fastapi.testclient import TestClient

from kshitij.llm.fake import canned
from kshitij.llm.types import ProviderRequest
from tests.layers.test_l1_api import A, B, graph
from tests.papers.test_papers_api import api, as_user, rows
from tests.papers.test_transcription_api import act, item, script

__all__ = ["api"]


def setup(database_url: str) -> None:
    """test_l1_api's chapter, plus the locked edge B -> A and the sessions B15 counted: A
    appeared in 2 of 3, B in none."""
    graph(database_url)
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO concept_edges (from_concept_id, to_concept_id, edge_type, prior_tier, "
            "reason, faculty_approved, approved_by, approved_at) "
            "VALUES (%s, %s, 'prerequisite', 'informed_high', 'root before log', true, 't', now())",
            (B, A),
        )
        for session, a in (("April Shift 1", True), ("April Shift 2", True), ("Jan", False)):
            for cid, appeared in ((A, a), (B, False)):
                conn.execute(
                    "INSERT INTO exam_overlay_yearly_frequency (concept_id, exam_type, year, "
                    "session, appeared) VALUES (%s, 'jee_mains', 2026, %s, %s)",
                    (cid, session, appeared),
                )


def generate(client: TestClient, layer: str, **body: Any) -> dict[str, Any]:
    out = client.post(
        f"/v1/layers/{layer}/generate",
        json={"scope_id": "MAT.C", **body},
        headers=as_user(client, "ops-1"),
    )
    assert out.status_code == 200, out.text
    return {c["concept_id"]: c for c in out.json()["concepts"]}


def approve_all(client: TestClient, run: dict[str, Any]) -> None:
    for c in run.values():
        if c["item_id"]:
            done = act(client, str(c["item_id"]), "approve")
            assert done.status_code == 200, done.text


def prompts(requests: list[ProviderRequest], layer: str) -> list[str]:
    return [r.prompt for r in requests if f"[[layer_{layer.lower()}]]" in r.prompt]


def test_l2_to_l4_in_order_with_counts_from_sql(api: TestClient, database_url: str) -> None:
    setup(database_url)
    with api:
        requests = script(api, canned)
        early = generate(api, "L2")
        approve_all(api, generate(api, "L1"))
        l2 = generate(api, "L2")
        l2_item = item(api, str(l2[A]["item_id"]))
        early_l3 = generate(api, "L3")
        approve_all(api, l2)
        l3 = generate(api, "L3")
        approve_all(api, l3)
        l4 = generate(api, "L4")
        approve_all(api, l4)
        read = {
            layer: api.get(f"/v1/layers/{layer}/{A}", headers=as_user(api, "faculty-1")).json()
            for layer in ("L2", "L3", "L4")
        }
        again = generate(api, "L2")

    # the order: L2 waits for L1, L3 for L2
    assert {c["status"] for c in early.values()} == {"blocked"}
    assert early[A]["reason"] == "L1 is not approved"
    assert {c["status"] for c in early_l3.values()} == {"blocked"}
    # L2: A is built from its question with the SQL counts as facts; B, with no question, is
    # staged as counts only, flagged, with no call
    assert (l2[A]["status"], l2[B]["status"]) == ("staged", "staged")
    assert [f["code"] for f in l2[B]["flags"]] == ["no_evidence"]
    assert l2[B]["attempts"] == 0
    (prompt,) = prompts(requests, "L2")
    assert f"Concept: {A}" in prompt
    assert "Sessions ingested: 3; this concept appeared in 2 of them" in prompt
    assert "Find the domain of log(x - 2)." in prompt
    assert "- Fake term: A fake definition of the concept." in prompt  # the approved L1
    assert l2_item["layer"] == "L2"
    overlays = rows(
        database_url,
        "SELECT concept_id, weightage, difficulty_label, lower(difficulty_range), "
        "jsonb_array_length(question_templates), evidence->>'sessions_appeared', approved_by "
        "FROM exam_overlays ORDER BY concept_id",
    )
    assert overlays == [
        (A, "high", "Easy-Medium", 1, 1, "2", "faculty-1"),  # 2 of 3 sessions
        (B, "low", None, None, 0, "0", "faculty-1"),
    ]
    # L3: one call per concept on the fill tier, with L1 and L2 in its context
    l3_prompts = prompts(requests, "L3")
    assert len(l3_prompts) == 2
    assert "- Weightage: HIGH" in next(p for p in l3_prompts if f"Concept: {A}" in p)
    assert {r.model for r in requests if "[[layer_l3]]" in r.prompt} == {"gemini-3.5-flash-lite"}
    assert rows(
        database_url,
        "SELECT concept_id, bloom_level, weekly_volume, faculty_approved "
        "FROM learning_objectives ORDER BY concept_id, position",
    ) == [(A, "apply", 3, True), (B, "apply", 3, True)]
    # L4: A's locked edge from B is annotated; B has none and is staged with no call
    assert [f["code"] for f in l4[B]["flags"]] == ["no_prerequisites"]
    (l4_prompt,) = prompts(requests, "L4")
    assert f"EDGE: {B} -> {A} | Domain of a root | prior tier informed_high" in l4_prompt
    assert rows(
        database_url,
        "SELECT from_concept_id, to_concept_id, strength, blocking_weight FROM concept_edges",
    ) == [(B, A, "hard", 0.8)]
    assert rows(database_url, "SELECT count(*) FROM concept_prerequisite_reviews") == [(2,)]
    # reads
    assert read["L2"]["record"]["weightage"] == "high"
    assert read["L2"]["factsheet"] is None
    assert read["L2"]["evidence_at_approval"]["sessions_total"] == 3
    assert len(read["L3"]["record"]["objectives"]) == 1
    assert read["L4"]["record"]["edges"][0]["strength"] == "hard"
    assert read["L4"]["state"] == "approved"
    # re-runs skip approved concepts with no call
    assert {c["reason"] for c in again.values()} == {"approved"}


def test_edits_pass_the_rules_and_approval_checks_the_counts_and_the_edges(
    api: TestClient, database_url: str
) -> None:
    setup(database_url)
    with api:
        script(api, canned)
        approve_all(api, generate(api, "L1"))
        l2 = generate(api, "L2")
        a2 = str(l2[A]["item_id"])
        draft = item(api, a2)["draft"]
        counted = act(api, a2, "edit", payload={**draft, "difficulty_reason": "In 2 papers."})
        emptied = act(api, a2, "edit", payload={**draft, "templates": []})
        b2 = str(l2[B]["item_id"])
        added = act(
            api,
            b2,
            "edit",
            payload={
                **item(api, b2)["draft"],
                "templates": draft["templates"],
                "difficulty": "Easy",
                "difficulty_reason": "Short.",
            },
        )
        assert act(api, a2, "approve").status_code == 200
        l3 = generate(api, "L3")
        a3 = str(l3[A]["item_id"])
        objective = item(api, a3)["draft"]["objectives"][0]
        vague = act(api, a3, "edit", payload={"concept_id": A, "objectives": [
            {**objective, "mastery": "good understanding"}]})  # fmt: skip
        approve_all(api, l3)
        l4 = generate(api, "L4")
        a4 = str(l4[A]["item_id"])
        prereqs = item(api, a4)["draft"]
        foreign = act(api, a4, "edit", payload={**prereqs, "edges": [
            {**prereqs["edges"][0], "from_concept_id": "MAT.C.T.X"}]})  # fmt: skip
        noted = act(api, a4, "edit", payload={**prereqs, "missing": [
            {"concept_id": "MAT.C.T.X", "reason": "Domains of roots come first."}]})  # fmt: skip

    assert counted.status_code == 422
    assert "no_counts" in counted.text
    assert emptied.status_code == 422  # A has a question: its templates are required
    assert "give 1 to 5 shapes" in emptied.text
    assert added.status_code == 200, added.text  # faculty may add shapes the model could not
    assert vague.status_code == 422
    assert "mastery_has_number" in vague.text
    assert foreign.status_code == 422
    assert "not a locked edge" in foreign.text
    assert noted.status_code == 200, noted.text
    assert rows(database_url, "SELECT missing->0->>'concept_id' FROM concept_prerequisite_reviews"
                ) == [("MAT.C.T.X",)]  # fmt: skip
    # the edge itself is unchanged: L4 never draws edges
    assert rows(database_url, "SELECT count(*) FROM concept_edges") == [(1,)]


def test_students_read_approved_objectives_of_concepts_they_can_see_and_no_overlay(
    api: TestClient, database_url: str
) -> None:
    setup(database_url)
    with api:
        script(api, canned)
        approve_all(api, generate(api, "L1"))
        approve_all(api, generate(api, "L2"))
        approve_all(api, generate(api, "L3"))
        unknown = api.get("/v1/layers/L5/" + A, headers=as_user(api, "faculty-1"))

    assert unknown.status_code == 422
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE student_api_role")
        hidden = conn.execute("SELECT count(*) FROM learning_objectives").fetchone()
        conn.execute("RESET ROLE")
        conn.execute("UPDATE concept_nodes SET status = 'published' WHERE concept_id = %s", (A,))
        conn.execute("SET ROLE student_api_role")
        shown = conn.execute("SELECT count(*) FROM learning_objectives").fetchone()
        try:
            conn.execute("SELECT count(*) FROM exam_overlays")
            overlay_read = True
        except psycopg.errors.InsufficientPrivilege:
            overlay_read = False
    assert (hidden, shown, overlay_read) == ((0,), (1,), False)
