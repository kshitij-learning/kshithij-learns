"""Runs, the worker endpoint and the manifest over HTTP (B07), with the app's own background
local queue."""

import time
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from kshitij.db import migrate
from kshitij.main import create_app
from tests.kernel.conftest import make_settings
from tools import dev_token


@pytest.fixture
def api(database_url: str, tmp_path: Path) -> TestClient:
    migrate.main(["upgrade", "head"])
    dev_token.init(tmp_path)
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES ('ops-1', 'ops', 't'), "
            "('admin-1', 'admin', 't'), ('faculty-1', 'faculty', 't'), ('worker-1', 'worker', 't')"
        )
        for n, group in ((1, "g1"), (2, "g1"), (3, "g2")):
            conn.execute(
                "INSERT INTO concept_nodes (concept_id, subject, level, name) "
                "VALUES (%s, 'Mathematics', 5, %s)",
                (f"K{n}", f"K{n}"),
            )
            conn.execute(
                "INSERT INTO node_manifest (concept_id, subject, chapter, topic_group, position) "
                "VALUES (%s, 'Mathematics', 'Functions', %s, %s)",
                (f"K{n}", group, n),
            )
    client = TestClient(create_app(make_settings(tmp_path, database_url=database_url)))
    client.headers["X-Keys"] = str(tmp_path)
    return client


def as_user(client: TestClient, uid: str) -> dict[str, str]:
    minted = dev_token.mint(Path(client.headers["X-Keys"]), uid, "test-project")
    return {"Authorization": f"Bearer {minted}"}


def wait_for(
    client: TestClient, run_id: str, headers: dict[str, str], state: str
) -> dict[str, Any]:
    deadline = time.monotonic() + 10
    while True:
        run: dict[str, Any] = client.get(f"/v1/runs/{run_id}", headers=headers).json()
        if run["state"] == state or time.monotonic() > deadline:
            return run
        time.sleep(0.05)


RUN = {"pipeline": "dummy", "subject": "Mathematics"}


def test_a_run_over_http_from_lock_to_success(api: TestClient) -> None:
    with api:
        admin, ops = as_user(api, "admin-1"), as_user(api, "ops-1")
        unlocked = api.post("/v1/runs", json=RUN, headers=ops)
        lock = api.post("/v1/manifest/lock", json={"subject": "Mathematics"}, headers=admin)
        created = api.post("/v1/runs", json=RUN, headers=ops)
        done = wait_for(api, created.json()["run_id"], ops, "succeeded")
        manifest = api.get("/v1/manifest?subject=Mathematics", headers=as_user(api, "faculty-1"))
        layers = api.get("/v1/manifest/K1/layers", headers=ops)

    assert (unlocked.status_code, unlocked.json()["code"]) == (422, "invalid_run")
    assert (lock.status_code, lock.json()["nodes"], lock.json()["locked_by"]) == (200, 3, "admin-1")
    assert created.status_code == 201, created.text
    assert (done["state"], done["steps"], done["attention"]) == ("succeeded", {"succeeded": 9}, [])
    assert [n["concept_id"] for n in manifest.json()["nodes"]] == ["K1", "K2", "K3"]
    assert manifest.json()["locks"]["Mathematics"]["nodes"] == 3
    assert [(x["layer"], x["state"]) for x in layers.json()["layers"]] == [
        ("dummy_a", "approved"),
        ("dummy_b", "approved"),
        ("dummy_c", "approved"),
    ]


def test_an_idempotency_key_starts_a_run_only_once(api: TestClient, database_url: str) -> None:
    with api:
        api.post(
            "/v1/manifest/lock", json={"subject": "Mathematics"}, headers=as_user(api, "admin-1")
        )
        ops = {**as_user(api, "ops-1"), "Idempotency-Key": "run-42"}
        first = api.post("/v1/runs", json=RUN, headers=ops)
        again = api.post("/v1/runs", json=RUN, headers=ops)
        other = api.post("/v1/runs", json={**RUN, "chapter": "Functions"}, headers=ops)
        wait_for(api, first.json()["run_id"], ops, "succeeded")

    assert first.json()["run_id"] == again.json()["run_id"]
    assert (other.status_code, other.json()["code"]) == (409, "idempotency_conflict")
    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT count(*) FROM pipeline_runs").fetchone() == (1,)


def test_pause_resume_and_the_worker_endpoint(api: TestClient, database_url: str) -> None:
    with api:
        api.post(
            "/v1/manifest/lock", json={"subject": "Mathematics"}, headers=as_user(api, "admin-1")
        )
        ops, worker = as_user(api, "ops-1"), as_user(api, "worker-1")
        run_id = api.post("/v1/runs", json=RUN, headers=ops).json()["run_id"]
        wait_for(api, run_id, ops, "succeeded")
        with psycopg.connect(database_url) as conn:
            row = conn.execute("SELECT step_id FROM pipeline_steps LIMIT 1").fetchone()
        assert row is not None
        executed = api.post(f"/v1/steps/{row[0]}/execute", headers=worker)
        by_ops = api.post(f"/v1/steps/{row[0]}/execute", headers=ops)
        missing = api.post("/v1/steps/00000000-0000-0000-0000-000000000001/execute", headers=worker)
        pause_done = api.post(f"/v1/runs/{run_id}/pause", headers=ops)
        resume_done = api.post(f"/v1/runs/{run_id}/resume", json={"run_cap_usd": "2"}, headers=ops)
        unknown = api.get("/v1/runs/00000000-0000-0000-0000-000000000001", headers=ops)
        unknown_pause = api.post("/v1/runs/00000000-0000-0000-0000-000000000001/pause", headers=ops)

    assert executed.json()["state"] == "succeeded"  # a redelivery changes nothing
    assert by_ops.status_code == 403
    assert (missing.status_code, missing.json()["code"]) == (404, "not_found")
    assert (pause_done.status_code, pause_done.json()["code"]) == (409, "run_conflict")
    assert (resume_done.status_code, resume_done.json()["code"]) == (409, "run_conflict")
    assert unknown.status_code == unknown_pause.status_code == 404


def test_a_paused_run_is_resumed_over_http(api: TestClient, database_url: str) -> None:
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute("INSERT INTO manifest_locks (subject, locked_by) VALUES ('Mathematics', 'a')")
        conn.execute(  # an inert pipeline run, paused, as an operator would leave it
            "INSERT INTO pipeline_runs (run_id, pipeline, subject, state, started_by) VALUES "
            "('00000000-0000-0000-0000-0000000000aa', 'dummy', 'Mathematics', 'paused', 'ops-1')"
        )
    with api:
        ops = as_user(api, "ops-1")
        resumed = api.post("/v1/runs/00000000-0000-0000-0000-0000000000aa/resume", headers=ops)

    assert (resumed.status_code, resumed.json()["state"]) == (200, "succeeded")  # no steps


def test_runs_are_listed_newest_first_with_their_spend(api: TestClient, database_url: str) -> None:
    ids = [f"00000000-0000-0000-0000-0000000000a{n}" for n in range(3)]
    with psycopg.connect(database_url, autocommit=True) as conn:
        for n, (run_id, state) in enumerate(zip(ids, ("failed", "paused", "failed"), strict=True)):
            conn.execute(
                "INSERT INTO pipeline_runs (run_id, pipeline, subject, state, started_by, "
                "created_at) VALUES (%s, 'dummy', 'Mathematics', %s, 'ops-1', "
                "now() - make_interval(hours => %s))",
                (run_id, state, n),
            )
        conn.execute(
            "INSERT INTO prompt_versions (task, version, sha256) VALUES ('t', 'v', %s)", ("x" * 64,)
        )
        for cost in ("0.25", "0.5"):
            conn.execute(
                "INSERT INTO llm_calls (service, task, prompt_version, tier, model, location, "
                "mode, run_id, attempt, status, cost_usd) VALUES "
                "('s', 't', 'v', 'fill', 'm', 'global', 'live', %s, 1, 'ok', %s)",
                (ids[1], cost),
            )
    with api:
        ops = as_user(api, "ops-1")
        first = api.get("/v1/runs?limit=2", headers=ops).json()
        rest = api.get(f"/v1/runs?limit=2&cursor={first['next_cursor']}", headers=ops).json()
        failed = api.get("/v1/runs?state=failed", headers=ops).json()
        bad = [
            api.get(f"/v1/runs?{q}", headers=ops)
            for q in ("cursor=garbage!", "cursor=e30=", "cursor=eyJhdCI6MX0=", "state=odd")
        ]
        by_faculty = api.get("/v1/runs", headers=as_user(api, "faculty-1"))

    assert [r["run_id"] for r in first["runs"]] == ids[:2]
    assert [float(r["spent_usd"]) for r in first["runs"]] == [0, 0.75]
    assert ([r["run_id"] for r in rest["runs"]], rest["next_cursor"]) == ([ids[2]], None)
    assert [r["run_id"] for r in failed["runs"]] == [ids[0], ids[2]]
    assert [b.status_code for b in bad] == [422, 200, 422, 422]  # {} is the first page
    assert by_faculty.status_code == 403


def test_manifest_access_and_errors(api: TestClient) -> None:
    with api:
        ops, faculty = as_user(api, "ops-1"), as_user(api, "faculty-1")
        by_ops = api.post("/v1/manifest/lock", json={"subject": "Mathematics"}, headers=ops)
        empty = api.post(
            "/v1/manifest/lock", json={"subject": "Biology"}, headers=as_user(api, "admin-1")
        )
        unknown = api.get("/v1/manifest/K9/layers", headers=faculty)
        bad_cursor = api.get("/v1/manifest?cursor=garbage!", headers=faculty)
        paged = api.get("/v1/manifest?limit=2", headers=faculty).json()

    assert by_ops.status_code == 403
    assert (empty.status_code, empty.json()["code"]) == (409, "manifest_conflict")
    assert (unknown.status_code, unknown.json()["code"]) == (404, "not_found")
    assert (bad_cursor.status_code, bad_cursor.json()["code"]) == (422, "invalid_query")
    assert len(paged["nodes"]) == 2
    assert paged["next_cursor"] is not None
    assert paged["locks"] == {"Mathematics": None}


def test_the_manifest_lists_layer_states_on_request(api: TestClient, database_url: str) -> None:
    """B41: the Studio's manifest board reads every node's layer states in one call."""
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO layer_status (scope_type, scope_id, layer, state, updated_by) VALUES "
            "('node', 'K1', 'L1', 'approved', 'f'), ('node', 'K1', 'L2', 'staged', 'f'), "
            "('subject', 'Mathematics', 'L9_vocab', 'pending', 'f')"
        )
    with api:
        faculty = as_user(api, "faculty-1")
        plain = api.get("/v1/manifest", headers=faculty).json()
        board = api.get("/v1/manifest?layers=true", headers=faculty).json()

    assert {n["layers"] for n in plain["nodes"]} == {None}
    assert [(n["concept_id"], n["layers"]) for n in board["nodes"]] == [
        ("K1", {"L1": "approved", "L2": "staged"}), ("K2", {}), ("K3", {}),
    ]  # fmt: skip
