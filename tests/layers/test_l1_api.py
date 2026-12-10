"""B20 over HTTP on a real database: L1 for every locked concept under a node, on the B18
loop with the fake model. Each concept is one `layer_l1` item with its sources beside it;
its mapped past-paper questions are the context (approved, not draft); a concept without any
is flagged `no_evidence`; approval writes the factsheet with evidence counted in SQL;
re-runs skip; the gate refuses an unlocked subject; students never see a draft."""

import json
from typing import Any

import psycopg
from fastapi.testclient import TestClient

from kshitij.llm.fake import canned, json_response
from kshitij.llm.types import ProviderRequest, ProviderResponse
from tests.papers.test_papers_api import api, as_user, rows
from tests.papers.test_transcription_api import act, item, script

__all__ = ["api"]
A, B, X = "MAT.C.T.A", "MAT.C.T.B", "MAT.C.T.X"


def graph(database_url: str, lock: bool = True) -> None:
    """A chapter with one topic group: A and B locked, X built but not in the manifest; A
    has one approved MCQ (with a supporting concept B) and one draft question."""
    with psycopg.connect(database_url, autocommit=True) as conn:
        nodes = [("MAT.C", 2, None, "Functions"), ("MAT.C.T", 3, "MAT.C", "Domain"),
                 (A, 5, "MAT.C.T", "Domain of a log"), (B, 5, "MAT.C.T", "Domain of a root"),
                 (X, 5, "MAT.C.T", "Not locked")]  # fmt: skip
        for cid, level, parent, name in nodes:
            conn.execute(
                "INSERT INTO concept_nodes (concept_id, subject, level, parent_id, name, status, "
                "typical_phrasing) VALUES (%s, 'Mathematics', %s, %s, %s, 'approved', %s)",
                (cid, level, parent, name, json.dumps([f"Find the {name.lower()}."])),
            )
        for i, cid in enumerate((A, B)):
            conn.execute(
                "INSERT INTO node_manifest (concept_id, subject, chapter, topic_group, position) "
                "VALUES (%s, 'Mathematics', 'MAT.C', 'MAT.C.T', %s)",
                (cid, i),
            )
        conn.execute(
            "INSERT INTO concept_sources (concept_id, source, line, text, source_sha256) "
            "VALUES (%s, 'JEE', 12, 'Domain and range of functions.', 'x')",
            (A,),
        )
        for qid, status, text in (("Q1", "approved", "Find the domain of log(x - 2)."),
                                  ("Q2", "draft", "A draft question, never shown.")):  # fmt: skip
            conn.execute(
                "INSERT INTO questions (question_id, exam_type, subject, question_text, "
                "question_type, correct_answer, order_in_paper, section, primary_concept_id, "
                "status) VALUES (%s, 'jee_mains', 'Mathematics', %s, 'MCQ', 'B', 1, "
                "'Section A', %s, %s)",
                (qid, text, A, status),
            )
        for label, text, ok in (("A", "$x > 0$", False), ("B", "$x > 2$", True)):
            conn.execute(
                "INSERT INTO question_options (question_id, option_label, option_text, "
                "is_correct) VALUES ('Q1', %s, %s, %s)",
                (label, text, ok),
            )
        conn.execute(
            "INSERT INTO question_supporting_concepts (question_id, concept_id) VALUES ('Q1', %s)",
            (B,),
        )
        if lock:
            conn.execute(
                "INSERT INTO manifest_locks (subject, locked_by) VALUES ('Mathematics', 't')"
            )


def generate(client: TestClient, uid: str = "ops-1", **body: Any) -> Any:
    return client.post(
        "/v1/layers/L1/generate",
        json={"scope_id": "MAT.C", **body},
        headers=as_user(client, uid),
    )


def l1_prompts(requests: list[ProviderRequest]) -> list[str]:
    return [r.prompt for r in requests if "[[layer_l1]]" in r.prompt]


def test_each_locked_concept_is_built_staged_and_approved(
    api: TestClient, database_url: str
) -> None:
    graph(database_url)
    with api:
        requests = script(api, canned)
        out = generate(api)
        by = {c["concept_id"]: c for c in out.json()["concepts"]}
        staged = item(api, str(by[A]["item_id"]))
        prompts = l1_prompts(requests)
        approved = act(api, str(by[A]["item_id"]), "approve")
        rejected = act(api, str(by[B]["item_id"]), "reject", reason="Too thin.",
                       reason_code="incomplete")  # fmt: skip
        read = api.get(f"/v1/layers/L1/{A}", headers=as_user(api, "faculty-1"))
        states = rows(
            database_url, "SELECT scope_id, state FROM layer_status WHERE layer = 'L1' ORDER BY 1"
        )
        calls = len(requests)
        again = generate(api)
        after_again = len(requests)
        fresh = generate(api, regenerate=True)

    assert out.status_code == 200, out.text
    body = out.json()
    assert (body["layer"], body["subject"]) == ("L1", "Mathematics")
    assert list(by) == [A, B]  # X is not in the manifest
    assert {c["status"] for c in by.values()} == {"staged"}
    assert by[A]["flags"] == []
    assert [f["code"] for f in by[B]["flags"]] == ["no_evidence"]
    # context: A's approved question with its marked answer; never the draft one
    prompt_a = next(p for p in prompts if f"Concept: {A}" in p)
    assert "Find the domain of log(x - 2)." in prompt_a
    assert "$x > 2$   [correct]" in prompt_a
    assert "A draft question" not in prompt_a
    assert "[JEE.12] Domain and range of functions." in prompt_a
    assert "Functions > Domain" in prompt_a
    prompt_b = next(p for p in prompts if f"Concept: {B}" in p)
    assert "no past-paper question is mapped" in prompt_b
    # the item, as faculty see it
    assert (staged["kind"], staged["layer"], staged["concept_id"]) == ("layer_l1", "L1", A)
    assert "Past-paper questions (1)" in staged["source_ref"]["text"]
    assert approved.status_code == 200, approved.text
    assert rejected.status_code == 200, rejected.text
    # approval writes the factsheet, with evidence counted in SQL
    sheet = rows(
        database_url,
        "SELECT faculty_approved, approved_by, evidence, traps, prompt_version "
        "FROM concept_factsheets",
    )
    assert len(sheet) == 1
    assert sheet[0][:2] == (True, "faculty-1")
    assert sheet[0][2] == {
        "questions": 1, "supporting_only": 0, "mcq": 1, "numeric": 0,
        "by_section": {"Section A": 1}, "sessions_appeared": 0, "sessions_total": 0,
    }  # fmt: skip
    assert len(sheet[0][3]) == 2
    assert sheet[0][4] == "layer_l1/v1"
    assert states == [(A, "approved"), (B, "rejected")]
    got = read.json()
    assert read.status_code == 200, read.text
    assert (got["state"], got["pending_item_id"]) == ("approved", None)
    assert got["factsheet"]["concept_id"] == A
    assert got["evidence"]["questions"] == 1
    # re-runs: approved A is skipped; rejected B is built again
    reruns = {c["concept_id"]: c for c in again.json()["concepts"]}
    assert (reruns[A]["status"], reruns[A]["reason"]) == ("skipped", "approved")
    assert reruns[B]["status"] == "staged"
    assert reruns[A]["attempts"] == 0  # no call for an approved concept
    assert after_again - calls == 0  # B's answer comes from the result cache
    regenerated = {c["concept_id"]: c["status"] for c in fresh.json()["concepts"]}
    assert regenerated == {A: "staged", B: "skipped"}  # B now waits for review
    # the approved factsheet stays served while its rebuild waits for review
    assert rows(database_url, "SELECT count(*) FROM concept_factsheets WHERE faculty_approved") == [
        (1,)
    ]


def test_faculty_edits_must_pass_the_same_rules(api: TestClient, database_url: str) -> None:
    graph(database_url)
    with api:
        script(api, canned)
        item_id = str(generate(api).json()["concepts"][0]["item_id"])
        draft = item(api, item_id)["draft"]
        bad = {**draft, "traps": ["Same.", "same."]}
        refused = act(api, item_id, "edit", payload=bad)
        renamed = act(api, item_id, "edit", payload={**draft, "concept_id": B})
        fixed = act(api, item_id, "edit", payload={**draft, "traps": ["One.", "Two.", "Three."]})

    assert refused.status_code == 422
    assert "traps_distinct" in refused.text
    assert renamed.status_code == 422
    assert fixed.status_code == 200, fixed.text
    assert rows(database_url, "SELECT traps FROM concept_factsheets") == [
        (["One.", "Two.", "Three."],)
    ]


def broken_factsheet(request: ProviderRequest) -> ProviderResponse:
    if "[[layer_l1]]" in request.prompt or "[[build_repair]]" in request.prompt:
        return json_response(
            {
                "concept_id": A,
                "definitions": [{"term": "t", "text": "Unpaired $x."}],
                "formulae": [],
                "no_formulae_reason": "",
                "solution_path": [
                    {"id": "S1", "parent": "", "action": "a", "uses": [], "wrong_branches": []},
                    {"id": "S2", "parent": "S1", "action": "b", "uses": [], "wrong_branches": []},
                ],
                "traps": ["x", "y"],
            }
        )
    return canned(request)


def test_a_factsheet_that_never_passes_goes_to_faculty_with_its_failures(
    api: TestClient, database_url: str
) -> None:
    graph(database_url)
    with api:
        requests = script(api, broken_factsheet)
        out = generate(api, scope_id=A)
        concept = out.json()["concepts"][0]
        staged = item(api, str(concept["item_id"]))

    assert concept["status"] == "human"
    assert "formulae_or_reason" in concept["reason"]
    assert "latex" in concept["reason"]
    assert concept["attempts"] == 3  # generate, repair, escalate
    assert {r.model for r in requests} == {"gemini-3.8-flash", "gemini-4-argon"}
    assert {f["code"] for f in staged["flags"]} == {"formulae_or_reason", "latex"}


def test_the_gate_and_the_roles(api: TestClient, database_url: str) -> None:
    graph(database_url, lock=False)
    with api:
        script(api, canned)
        unlocked = generate(api)
        faculty = generate(api, uid="faculty-1")
        with psycopg.connect(database_url, autocommit=True) as conn:
            conn.execute(
                "INSERT INTO manifest_locks (subject, locked_by) VALUES ('Mathematics', 't')"
            )
        unknown = generate(api, scope_id="MAT.NOPE")
        unlisted = generate(api, scope_id=X)
        unread = api.get("/v1/layers/L1/MAT.NOPE", headers=as_user(api, "faculty-1"))
        student = api.get(f"/v1/layers/L1/{A}", headers=as_user(api, "student-1"))
        bad_layer = api.post(
            "/v1/layers/L6/generate", json={"scope_id": A}, headers=as_user(api, "ops-1")
        )
        item_id = str(generate(api, scope_id=A).json()["concepts"][0]["item_id"])
        assert act(api, item_id, "approve").status_code == 200

    assert (unlocked.status_code, unlocked.json()["code"]) == (409, "not_locked")
    assert faculty.status_code == 403
    assert (unknown.status_code, unknown.json()["code"]) == (404, "not_found")
    assert (unlisted.status_code, unlisted.json()["code"]) == (422, "no_concepts")
    assert unread.status_code == 404
    assert student.status_code == 403
    assert bad_layer.status_code == 422
    # students see an approved factsheet only for a concept they can see (published or
    # fixture); this one is approved, not published
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE student_api_role")
        hidden = conn.execute("SELECT count(*) FROM concept_factsheets").fetchone()
        conn.execute("RESET ROLE")
        conn.execute("UPDATE concept_nodes SET status = 'published' WHERE concept_id = %s", (A,))
        conn.execute("SET ROLE student_api_role")
        shown = conn.execute("SELECT count(*) FROM concept_factsheets").fetchone()
    assert (hidden, shown) == ((0,), (1,))
