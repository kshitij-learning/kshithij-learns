"""The concept graph over HTTP on a real database, with the fake model (B10): Pass 1 stages
one item per chapter with draft nodes and their source lines; a re-run calls nothing;
faculty approval writes approved nodes and manifest rows; edges wait for every chapter;
Pass 2 writes phrasings; edges are staged and approved per chapter; the lock gate names
what is missing, then locks. Also: the human queue, stable ids on a rebuild, near-duplicate
flags, cycles refused at approval, roles, and what students can see."""

import json
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from kshitij.db import migrate
from kshitij.llm.fake import canned, json_response
from kshitij.llm.types import EmbedRequest, EmbedResponse, ProviderRequest, ProviderResponse
from kshitij.main import create_app
from tests.kernel.conftest import make_settings
from tools import dev_token

ROLES = {"ops-1": "ops", "admin-1": "admin", "faculty-1": "faculty"}
SUBJECT = "Mathematics"
FIRST = ["MAT.SETS", "MAT.REL_FUNC"]


@pytest.fixture
def api(database_url: str, tmp_path: Path) -> TestClient:
    migrate.main(["upgrade", "head"])
    dev_token.init(tmp_path)
    with psycopg.connect(database_url, autocommit=True) as conn:
        for uid, role in ROLES.items():
            conn.execute(
                "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES (%s, %s, 't')",
                (uid, role),
            )
    client = TestClient(create_app(make_settings(tmp_path, database_url=database_url)))
    client.headers["X-Keys"] = str(tmp_path)
    return client


def user(client: TestClient, uid: str) -> dict[str, str]:
    minted = dev_token.mint(Path(client.headers["X-Keys"]), uid, "test-project")
    return {"Authorization": f"Bearer {minted}"}


def rows(url: str, sql: str, *args: Any) -> list[tuple[Any, ...]]:
    with psycopg.connect(url) as conn:
        return conn.execute(sql, args).fetchall()


def script(client: TestClient, fn: Callable[[ProviderRequest], ProviderResponse]) -> None:
    client.app.state.gateway.provider.script = fn  # type: ignore[attr-defined]


def items(client: TestClient, kind: str, state: str = "pending") -> list[dict[str, Any]]:
    out = client.get(
        "/v1/review/items",
        params={"kind": kind, "state": state, "limit": 200},
        headers=user(client, "faculty-1"),
    )
    assert out.status_code == 200, out.text
    return out.json()["items"]  # type: ignore[no-any-return]


def approve_all(client: TestClient, kind: str) -> None:
    pending = items(client, kind)
    for start in range(0, len(pending), 50):
        batch = [
            {"item_id": i["item_id"], "version": i["version"]} for i in pending[start : start + 50]
        ]
        out = client.post(
            "/v1/review/items/bulk",
            json={"action": "approve", "items": batch},
            headers=user(client, "faculty-1"),
        )
        assert out.status_code == 200, out.text
        assert all(r["ok"] for r in out.json()["results"]), out.text


def run(client: TestClient, step: str, body: dict[str, Any] | None = None) -> Any:
    out = client.post(f"/v1/graph/{SUBJECT}/{step}", json=body, headers=user(client, "ops-1"))
    assert out.status_code == 200, out.text
    return out.json()


def test_the_whole_build_on_the_fake_model(api: TestClient, database_url: str) -> None:
    with api:
        first = run(api, "hierarchy")
        calls = rows(database_url, "SELECT count(*) FROM llm_calls WHERE task = 'graph_hierarchy'")
        again = run(api, "hierarchy")
        early = api.post(f"/v1/graph/{SUBJECT}/edges", headers=user(api, "ops-1"))
        refused = api.post(f"/v1/graph/{SUBJECT}/lock", headers=user(api, "admin-1"))
        approve_all(api, "graph_chapter")
        props = run(api, "properties")
        edges = run(api, "edges")
        half = api.post(f"/v1/graph/{SUBJECT}/lock", headers=user(api, "admin-1"))
        approve_all(api, "graph_edges")
        locked = api.post(f"/v1/graph/{SUBJECT}/lock", headers=user(api, "admin-1"))
        rerun = api.post(f"/v1/graph/{SUBJECT}/hierarchy", headers=user(api, "ops-1"))
        report = api.get(f"/v1/graph/{SUBJECT}", headers=user(api, "faculty-1")).json()

    # Pass 1: one call and one staged item per chapter; a re-run calls nothing.
    assert [s["status"] for s in first["steps"]] == ["staged"] * 27
    assert calls == [(27,)]
    assert {(s["status"], s["reason"]) for s in again["steps"]} == {("skipped", "pending")}
    assert again["cost_usd"] == "0"
    # Edges wait for every chapter; the lock names what is missing.
    assert early.status_code == 409
    assert early.json()["code"] == "hierarchy_not_approved"
    assert refused.status_code == 409
    assert "chapters not approved" in refused.json()["detail"]
    # Pass 2 writes directly; Pass 3 stages one item per chapter.
    assert {s["status"] for s in props["steps"]} == {"written"}
    assert [s["status"] for s in edges["steps"]] == ["staged"] * 27
    assert half.status_code == 409
    assert "edges not approved" in half.json()["detail"]
    # The gate is met and the manifest is locked; a locked subject refuses a rebuild.
    assert locked.status_code == 200, locked.text
    assert locked.json()["locked"] is True
    assert rerun.status_code == 409
    assert rerun.json()["code"] == "locked"

    concepts = rows(
        database_url,
        "SELECT count(*), count(*) FILTER (WHERE status = 'approved'), "
        "count(*) FILTER (WHERE typical_phrasing IS NOT NULL) FROM concept_nodes "
        "WHERE subject = %s AND level = 5",
        SUBJECT,
    )[0]
    manifest = rows(database_url, "SELECT count(*) FROM node_manifest WHERE subject = %s", SUBJECT)
    assert concepts[0] == concepts[1] == concepts[2] == manifest[0][0] > 27
    sources = rows(
        database_url,
        "SELECT s.text, s.source_sha256 FROM concept_sources s "
        "WHERE s.concept_id = 'MAT.SETS.CORE.MAIN.C1' ORDER BY s.source, s.line",
    )
    assert [r[0] for r in sources] == [
        "1.     Sets",  # CBSE.44, the chapter's first line
        "MATHEMATICS UNIT 1: SETS, RELATIONS AND FUNCTIONS:",  # JEE.1
    ]
    assert {r[1] for r in sources} <= set(report["sources"].values())
    assert report["edges"] > 0
    assert report["approved_concepts"] == concepts[0]
    assert report["stale_citations"] == 0
    assert report["sources_match_cut"] is True
    assert {c["state"] for c in report["chapters"]} == {"approved"}
    spent = rows(database_url, "SELECT sum(cost_usd) FROM llm_calls WHERE task LIKE 'graph%%'")
    assert report["cost_usd"] == str(spent[0][0].normalize())  # every pass, priced by tokens
    # The fake cites only JEE lines that name the chapter, so some units stay uncovered.
    assert all(u["unit"].startswith("UNIT ") for u in report["uncovered_units"])


def test_a_chapter_that_fails_its_checks_goes_to_the_human_queue(
    api: TestClient, database_url: str
) -> None:
    bad = {"chapter_id": "MAT.SETS", "nodes": [
        {"concept_id": "MAT.SETS.X", "level": 3, "parent_id": "MAT.SETS", "name": "X",
         "sources": ["JEE.999"]}]}  # fmt: skip
    with api:
        script(api, lambda r: json_response(bad) if "[[graph_" in r.prompt else canned(r))
        out = run(api, "hierarchy", {"chapters": ["MAT.SETS"]})
        [item] = items(api, "graph_chapter")
        approve = api.post(
            f"/v1/review/items/{item['item_id']}/approve",
            json={"version": item["version"]},
            headers=user(api, "faculty-1"),
        )
        script(api, canned)
        good = json.loads(canned_text("MAT.SETS"))
        edit = api.post(
            f"/v1/review/items/{item['item_id']}/edit",
            json={"version": item["version"], "payload": good},
            headers=user(api, "faculty-1"),
        )

    [step] = out["steps"]
    assert (step["status"], step["attempts"]) == ("human", 3)
    assert {f["code"] for f in step["flags"]} == {"citation", "leaf"}
    # Nothing is written until faculty fix it, and a flagged draft cannot just be approved.
    assert approve.status_code == 422
    assert edit.status_code == 200, edit.text
    assert rows(
        database_url,
        "SELECT status, count(*) FROM concept_nodes WHERE chapter_id = 'MAT.SETS' GROUP BY 1",
    ) == [("approved", 1 + len(good["nodes"]))]


def canned_text(chapter_id: str) -> str:
    """What the fake model answers for one chapter's Pass 1."""
    from kshitij.graph.builder import hierarchy_variables
    from kshitij.graph.sources import load
    from kshitij.llm.prompts import load_prompt

    src = load(SUBJECT)
    variables = hierarchy_variables(src, src.chapter(chapter_id))
    prompt = load_prompt("graph_hierarchy", "v1").render(variables)
    request = ProviderRequest(
        model="m",
        location="l",
        prompt=prompt,
        max_output_tokens=10,
        response_schema=None,
        thinking_level=None,
    )
    return canned(request).text


def test_a_rebuilt_chapter_keeps_its_ids(api: TestClient, database_url: str) -> None:
    renamed = json.loads(canned_text("MAT.SETS").replace("MAT.SETS.CORE", "MAT.SETS.BASICS"))
    with api:
        run(api, "hierarchy", {"chapters": ["MAT.SETS"]})
        before = rows(database_url, "SELECT concept_id FROM concept_nodes "
                      "WHERE chapter_id = 'MAT.SETS' ORDER BY 1")  # fmt: skip
        [item] = items(api, "graph_chapter")
        api.post(
            f"/v1/review/items/{item['item_id']}/reject",
            json={"version": item["version"], "reason": "Too coarse.", "reason_code": "other"},
            headers=user(api, "faculty-1"),
        )
        script(api, lambda r: json_response(renamed) if "[[graph_" in r.prompt else canned(r))
        out = run(api, "hierarchy", {"chapters": ["MAT.SETS"]})
        [again] = items(api, "graph_chapter")

    assert out["steps"][0]["status"] == "staged"
    after = rows(database_url, "SELECT concept_id FROM concept_nodes "
                 "WHERE chapter_id = 'MAT.SETS' ORDER BY 1")  # fmt: skip
    assert after == before  # same level, parent and name: the earlier ids
    assert {n["concept_id"] for n in again["draft"]["nodes"]} == {r[0] for r in before} - {
        "MAT.SETS"
    }


def test_near_duplicates_are_flagged(api: TestClient) -> None:
    def same(request: EmbedRequest) -> EmbedResponse:
        return EmbedResponse([1.0] + [0.0] * (request.dimensions - 1), 5)

    with api:
        api.app.state.gateway.provider.embed_script = same  # type: ignore[attr-defined]
        out = run(api, "hierarchy", {"chapters": FIRST})

    codes = [f["code"] for s in out["steps"] for f in s["flags"]]
    assert codes.count("near_duplicate") > 0


def test_off_syllabus_chapters_are_left_out(api: TestClient, database_url: str) -> None:
    with api:
        run(api, "hierarchy")
        pending = items(api, "graph_chapter")
        lp = next(i for i in pending if i["entity_id"] == "MAT.LP")
        api.post(
            f"/v1/review/items/{lp['item_id']}/reject",
            json={"version": lp["version"], "reason": "Not in JEE 2026.",
                  "reason_code": "off_syllabus"},
            headers=user(api, "faculty-1"),
        )  # fmt: skip
        approve_all(api, "graph_chapter")
        rerun = run(api, "hierarchy", {"chapters": ["MAT.LP"]})
        edges = run(api, "edges")
        report = api.get(f"/v1/graph/{SUBJECT}", headers=user(api, "ops-1")).json()

    assert rerun["steps"][0]["reason"] == "excluded"
    lp_step = next(s for s in edges["steps"] if s["entity_id"] == "MAT.LP")
    assert lp_step["reason"] == "excluded"
    states = {c["chapter_id"]: c["state"] for c in report["chapters"]}
    assert states["MAT.LP"] == "excluded"
    assert rows(database_url, "SELECT count(*) FROM node_manifest WHERE chapter = 'MAT.LP'") == [
        (0,)
    ]


def edge_edit(chapter_id: str, a: str, b: str) -> dict[str, Any]:
    return {
        "chapter_id": chapter_id,
        "edges": [{"from_concept_id": a, "to_concept_id": b, "prior_tier": "sometimes",
                   "category": "topical", "reason": "One is built on the other."}],
        "new_nodes": [],
    }  # fmt: skip


def test_an_edit_that_closes_a_cycle_is_refused(api: TestClient, database_url: str) -> None:
    sets, rel = "MAT.SETS.CORE.MAIN.C1", "MAT.REL_FUNC.CORE.MAIN.C1"
    with api:
        run(api, "hierarchy")
        approve_all(api, "graph_chapter")
        run(api, "edges")
        pending = {i["entity_id"]: i for i in items(api, "graph_edges")}
        faculty = user(api, "faculty-1")
        first = api.post(
            f"/v1/review/items/{pending['MAT.REL_FUNC']['item_id']}/edit",
            json={"version": pending["MAT.REL_FUNC"]["version"],
                  "payload": edge_edit("MAT.REL_FUNC", sets, rel)},
            headers=faculty,
        )  # fmt: skip
        closing = api.post(
            f"/v1/review/items/{pending['MAT.SETS']['item_id']}/edit",
            json={"version": pending["MAT.SETS"]["version"],
                  "payload": edge_edit("MAT.SETS", rel, sets)},
            headers=faculty,
        )  # fmt: skip

    assert first.status_code == 200, first.text
    assert closing.status_code == 422
    assert "cycle" in closing.json()["detail"]
    assert rows(
        database_url, "SELECT from_concept_id, to_concept_id, approved_by FROM concept_edges"
    ) == [(sets, rel, "faculty-1")]


def test_the_lock_refuses_nodes_outside_the_graph(api: TestClient, database_url: str) -> None:
    with psycopg.connect(database_url, autocommit=True) as conn:  # the B09 demo seed in dev
        conn.execute("INSERT INTO concept_nodes (concept_id, subject, level, name) "
                     "VALUES ('K1', 'Mathematics', 5, 'Domain')")  # fmt: skip
        conn.execute("INSERT INTO node_manifest (concept_id, subject, chapter, topic_group) "
                     "VALUES ('K1', 'Mathematics', 'Functions', 'g1')")  # fmt: skip
    with api:
        run(api, "hierarchy")
        approve_all(api, "graph_chapter")
        run(api, "properties")
        run(api, "edges")
        approve_all(api, "graph_edges")
        refused = api.post(f"/v1/graph/{SUBJECT}/lock", headers=user(api, "admin-1"))

    assert refused.status_code == 409
    assert "outside the approved graph: K1" in refused.json()["detail"]


def test_roles_and_inputs(api: TestClient) -> None:
    with api:
        faculty, ops = user(api, "faculty-1"), user(api, "ops-1")
        runs = api.post(f"/v1/graph/{SUBJECT}/hierarchy", headers=faculty)
        reads = api.get(f"/v1/graph/{SUBJECT}", headers=faculty)
        lock = api.post(f"/v1/graph/{SUBJECT}/lock", headers=ops)
        nobody = api.get(f"/v1/graph/{SUBJECT}")
        biology = api.get("/v1/graph/Biology", headers=ops)
        unknown = api.post(f"/v1/graph/{SUBJECT}/hierarchy", json={"chapters": ["MAT.NOPE"]},
                           headers=ops)  # fmt: skip

    assert (runs.status_code, reads.status_code, lock.status_code) == (403, 200, 403)
    assert (nobody.status_code, biology.status_code) == (401, 422)
    assert unknown.status_code == 422
    assert unknown.json()["code"] == "unknown_chapter"
    assert [c["state"] for c in reads.json()["chapters"]] == ["not_built"] * 27


def test_students_see_fixture_and_published_concepts_only(
    api: TestClient, database_url: str
) -> None:
    with api:
        run(api, "hierarchy", {"chapters": ["MAT.SETS"]})
    with psycopg.connect(database_url) as conn:
        conn.execute("INSERT INTO concept_nodes (concept_id, subject, level, name, fixture) "
                     "VALUES ('FIX.MAT', 'Mathematics', 1, 'Fixture', true)")  # fmt: skip
        conn.execute("UPDATE concept_nodes SET status = 'published' "
                     "WHERE concept_id = 'MAT.SETS.CORE.MAIN.C1'")  # fmt: skip
        login = f"graph_{uuid.uuid4().hex[:8]}"
        conn.execute(f"CREATE ROLE {login} LOGIN IN ROLE studio_api_role")
        conn.execute(f"SET ROLE {login}")  # a member of the studio role, as kshitij_app is
        studio = conn.execute("SELECT count(*) FROM concept_nodes WHERE status = 'draft'")
        drafts = studio.fetchone()
        conn.execute("UPDATE concept_nodes SET built_by = 'studio' WHERE chapter_id = 'MAT.SETS'")
        conn.execute("RESET ROLE")
        conn.execute("SET ROLE student_api_role")
        seen = conn.execute("SELECT concept_id FROM concept_nodes ORDER BY 1").fetchall()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT * FROM concept_sources")
    assert seen == [("FIX.MAT",), ("MAT.SETS.CORE.MAIN.C1",)]
    assert drafts is not None
    assert drafts[0] > 0
