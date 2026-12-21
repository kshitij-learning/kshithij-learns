"""B15 over HTTP on a real database: approved Mathematics questions are mapped onto a small
locked graph. A lexical pattern decides first; otherwise the model picks one of the 5
nearest locked concepts (an unlocked concept is never a candidate); supporting concepts are
kept only at 0.75 or more, and only from the candidates; low confidence goes to faculty;
every mapping is recorded with its signal; L2 rows and co_tested_with edges follow;
re-runs skip; agreement is measured against a tagged sample."""

import re
from pathlib import Path
from typing import Any

import psycopg
from fastapi.testclient import TestClient

from kshitij.llm.fake import CANDIDATE, canned, json_response
from kshitij.llm.types import ProviderRequest, ProviderResponse
from tests.papers.test_papers_api import api, as_user, rows
from tests.papers.test_transcription_api import act, item, ready, run, script

__all__ = ["api"]
LOCKED = [f"MAT.T.{c}" for c in "ABCDEFG"]
UNLOCKED = "MAT.T.X"
NUMBER = re.compile(r"Fake transcription of question (\d+):")


def graph(database_url: str, lock: bool = True) -> None:
    with psycopg.connect(database_url, autocommit=True) as conn:
        for cid in [*LOCKED, UNLOCKED]:
            conn.execute(
                "INSERT INTO concept_nodes (concept_id, subject, level, name, status) "
                "VALUES (%s, 'Mathematics', 5, %s, 'approved')",
                (cid, f"Concept {cid[-1]}"),
            )
        for i, cid in enumerate(LOCKED):
            conn.execute(
                "INSERT INTO node_manifest (concept_id, subject, chapter, topic_group, position) "
                "VALUES (%s, 'Mathematics', 'MAT.T', 'MAT.T', %s)",
                (cid, i),
            )
        if lock:
            conn.execute(
                "INSERT INTO manifest_locks (subject, locked_by) VALUES ('Mathematics', 't')"
            )


def number(request: ProviderRequest) -> int:
    found = NUMBER.search(request.prompt)
    return int(found.group(1)) if found else 0


def mapping_model(request: ProviderRequest) -> ProviderResponse:
    """Q3 is a low-confidence pick; Q4 has one strong and one weak supporting concept; Q5's
    supporting answer names a concept that is not a candidate, every time."""
    ids = CANDIDATE.findall(request.prompt)
    n = number(request)
    if "[[concept_pick]]" in request.prompt and "[[build_repair]]" not in request.prompt:
        return json_response(
            {"concept_id": ids[0], "confidence": 0.4 if n == 3 else 0.9, "reason": "r"}
        )
    if "[[concept_support]]" in request.prompt or "[[build_repair]]" in request.prompt:
        if n == 4:
            return json_response(
                {
                    "supporting": [
                        {"concept_id": ids[0], "confidence": 0.8, "reason": "needed"},
                        {"concept_id": ids[1], "confidence": 0.5, "reason": "maybe"},
                    ]
                }
            )
        if n == 5:
            return json_response(
                {"supporting": [{"concept_id": "MAT.NOPE", "confidence": 0.9, "reason": "x"}]}
            )
        return json_response({"supporting": []})
    return canned(request)


def mathematics_approved(client: TestClient, tmp_path: Path, pattern: str = "MAT.T.A") -> Any:
    ready(client)
    item_id = run(client, subjects=["Mathematics"]).json()["subjects"][0]["item_id"]
    assert act(client, item_id, "approve").status_code == 200
    ops = as_user(client, "ops-1")
    filled = client.post("/v1/embeddings/backfill", json={"kind": "concepts"}, headers=ops)
    assert filled.status_code == 200, filled.text
    patterns = tmp_path / "lexical.toml"
    patterns.write_text(
        "[[pattern]]\nsubject = 'Mathematics'\nregex = 'question 1:'\n"
        f"concept_id = '{pattern}'\nconfidence = 0.92\n"
    )
    client.app.state.mapper.patterns_path = patterns  # type: ignore[attr-defined]
    return script(client, mapping_model)


def map_run(client: TestClient, uid: str = "ops-1", **body: Any) -> Any:
    return client.post(
        "/v1/mapping/run",
        json={"subject": "Mathematics", **body},
        headers=as_user(client, uid),
    )


def test_questions_are_mapped_cheapest_signal_first(
    api: TestClient, database_url: str, tmp_path: Path
) -> None:
    graph(database_url)
    with api:
        requests = mathematics_approved(api, tmp_path)
        before = len(requests)
        out = map_run(api)
        calls = len(requests) - before
        again = map_run(api)
        review = item(api, out.json()["review_item_ids"][0])
        by_paper = api.get(
            "/v1/mapping/papers/JEE_APR26_4S2", headers=as_user(api, "faculty-1")
        ).json()
        none = api.get("/v1/mapping/papers/NOPE", headers=as_user(api, "faculty-1")).json()

    assert out.status_code == 200, out.text
    body = out.json()
    mapped = {m["question_id"][-3:]: m for m in body["mapped"]}
    assert len(mapped) == 25
    assert mapped["001"]["signal"] in ("lexical", "lexical+semantic")
    assert mapped["001"]["concept_id"] == "MAT.T.A"
    assert all(m["signal"] == "llm" for k, m in mapped.items() if k != "001")
    assert all(len(m["candidates"]) == 5 for m in mapped.values())
    assert all(UNLOCKED not in m["candidates"] for m in mapped.values())
    assert (mapped["003"]["status"], mapped["003"]["confidence"]) == ("review", 0.4)
    assert mapped["004"]["supporting"] == [mapped["004"]["candidates"][1]]  # 0.8 kept, 0.5 not
    assert mapped["005"]["supporting"] == []  # a non-candidate twice: nothing kept
    # one pick (none for Q1) and one supporting call each, plus Q5's repair
    assert calls == 24 + 25 + 1
    assert body["skipped"] == 0
    assert body["frequency_rows"] == 7
    assert body["co_tested_edges"] == 1
    assert review["kind"] == "concept_map"
    assert [q["question_id"] for q in review["draft"]["questions"]] == ["JEE_APR26_4S2_Q003"]
    assert again.json()["skipped"] == 25
    assert again.json()["mapped"] == []
    listed = by_paper["questions"]
    assert [q["question_id"][-3:] for q in listed] == sorted(mapped)  # paper order
    assert {q["subject"] for q in listed} == {"Mathematics"}
    assert next(q for q in listed if q["question_id"].endswith("003"))["status"] == "review"
    assert none == {"paper_id": "NOPE", "questions": []}
    assert rows(
        database_url,
        "SELECT count(*) FILTER (WHERE primary_concept_id IS NOT NULL), "
        "count(*) FILTER (WHERE is_multi_concept) FROM questions",
    ) == [(24, 1)]
    assert rows(
        database_url, "SELECT count(*) FROM decision_log WHERE kind = 'concept_mapping'"
    ) == [(25,)]
    assert rows(
        database_url,
        "SELECT count(*) FILTER (WHERE appeared) > 0, count(*) "
        "FROM exam_overlay_yearly_frequency WHERE year = 2026",
    ) == [(True, 7)]


def test_faculty_settle_a_low_confidence_mapping(
    api: TestClient, database_url: str, tmp_path: Path
) -> None:
    graph(database_url)
    with api:
        mathematics_approved(api, tmp_path)
        item_id = map_run(api).json()["review_item_ids"][0]
        draft = item(api, item_id)["draft"]
        draft["questions"][0]["concept_id"] = UNLOCKED
        unlocked = act(api, item_id, "edit", payload=draft)
        draft["questions"][0]["concept_id"] = "MAT.T.B"
        edited = act(api, item_id, "edit", payload=draft)
        history = api.get(
            "/v1/mapping/questions/JEE_APR26_4S2_Q003", headers=as_user(api, "faculty-1")
        )

    assert unlocked.status_code in (409, 422)
    assert "not in the locked Mathematics manifest: MAT.T.X" in unlocked.text
    assert edited.status_code == 200, edited.text
    assert rows(
        database_url,
        "SELECT primary_concept_id, concept_confidence FROM questions "
        "WHERE question_id = 'JEE_APR26_4S2_Q003'",
    ) == [("MAT.T.B", 1.0)]
    assert [(m["status"], m["concept_id"]) for m in history.json()["mappings"]] == [
        ("applied", "MAT.T.B"),
        ("review", draft["questions"][0]["candidates"][0]),
    ]


def test_agreement_with_a_tagged_sample(api: TestClient, database_url: str, tmp_path: Path) -> None:
    graph(database_url)
    with api:
        mathematics_approved(api, tmp_path)
        mapped = {m["question_id"]: m for m in map_run(api).json()["mapped"]}
        q2 = mapped["JEE_APR26_4S2_Q002"]["concept_id"]
        other = next(c for c in LOCKED if c != q2)
        found = api.post(
            "/v1/mapping/agreement",
            json={
                "tags": [
                    {"question_id": "JEE_APR26_4S2_Q001", "concept_id": "MAT.T.A"},
                    {"question_id": "JEE_APR26_4S2_Q002", "concept_id": other},
                    {"question_id": "JEE_APR26_4S2_Q003", "concept_id": "MAT.T.C"},
                ]
            },
            headers=as_user(api, "faculty-1"),
        )

    body = found.json()
    assert (body["tagged"], body["agreed"], body["unmapped"]) == (3, 1, 1)
    assert body["agreement"] == 0.3333
    assert body["by_signal"]["llm"] == [0, 1]
    assert body["by_signal"]["unmapped"] == [0, 1]
    assert [d["question_id"] for d in body["disagreements"]] == [
        "JEE_APR26_4S2_Q002",
        "JEE_APR26_4S2_Q003",
    ]


def test_a_graph_must_be_locked_and_patterns_must_name_locked_concepts(
    api: TestClient, database_url: str, tmp_path: Path
) -> None:
    graph(database_url, lock=False)
    with api:
        mathematics_approved(api, tmp_path, pattern=UNLOCKED)
        not_locked = map_run(api)
        with psycopg.connect(database_url, autocommit=True) as conn:
            conn.execute(
                "INSERT INTO manifest_locks (subject, locked_by) VALUES ('Mathematics', 't')"
            )
        bad = map_run(api)
        faculty = map_run(api, uid="faculty-1")

    assert not_locked.status_code == 409
    assert not_locked.json()["code"] == "not_locked"
    assert bad.status_code == 422
    assert "MAT.T.X" in bad.json()["detail"]
    assert faculty.status_code == 403


def test_the_shipped_patterns_file_loads_and_is_empty() -> None:
    from kshitij.mapping import lexical

    patterns, problems = lexical.load()
    assert (patterns, problems) == ([], [])
