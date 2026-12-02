"""The build loop over HTTP on a real database (B18): the exit through the API, the rows it
leaves (ledger, decisions, the review item), the human queue worked in the review API, skip on
re-run, Idempotency-Key, roles, and no dummy contract in prod."""

from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from kshitij.db import migrate
from kshitij.kernel.config import Settings
from kshitij.main import create_app
from tests.kernel.conftest import make_settings
from tools import dev_token

ROLES = {"ops-1": "ops", "admin-1": "admin", "faculty-1": "faculty"}
BODY = {"entity_id": "item-1", "subject": "Mathematics"}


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


def as_user(client: TestClient, uid: str) -> dict[str, str]:
    minted = dev_token.mint(Path(client.headers["X-Keys"]), uid, "test-project")
    return {"Authorization": f"Bearer {minted}"}


def rows(url: str, sql: str, *args: Any) -> list[tuple[Any, ...]]:
    with psycopg.connect(url) as conn:
        return conn.execute(sql, args).fetchall()


def test_the_exit_through_the_api(api: TestClient, database_url: str) -> None:
    with api:
        ops = as_user(api, "ops-1")
        listed = api.get("/v1/build/contracts", headers=ops).json()["contracts"]
        out = api.post("/v1/build/dummy_card/run", json=BODY, headers=ops)
        again = api.post("/v1/build/dummy_card/run", json=BODY, headers=ops).json()

    assert [(c["name"], c["tier"], c["escalate_to"], c["rules"]) for c in listed] == [
        ("dummy_card", "fill", "author", ["title_present", "summary_sentence"])
    ]
    assert out.status_code == 200, out.text
    trace = out.json()
    assert trace["status"] == "staged"
    assert [
        (a["step"], a["tier"], [v["rule"] for v in a["violations"]]) for a in trace["attempts"]
    ] == [
        ("generate", "fill", ["title_present", "summary_sentence"]),
        ("repair", "fill", ["summary_sentence"]),
        ("escalate", "author", []),
    ]
    assert (again["status"], again["attempts"]) == ("skipped", [])  # waiting for review

    calls = rows(
        database_url,
        "SELECT task, model, status FROM llm_calls WHERE entity_type = 'dummy' "
        "AND entity_id = 'item-1' ORDER BY created_at",
    )
    assert calls == [
        ("build_dummy", "gemini-3.5-flash-lite", "ok"),
        ("build_repair", "gemini-3.5-flash-lite", "ok"),
        ("build_dummy", "gemini-4-argon", "ok"),
    ]
    decisions = rows(
        database_url,
        "SELECT kind, alternatives->>'rule', (alternatives->>'attempt')::int, call_id IS NOT NULL "
        "FROM decision_log WHERE entity_type = 'dummy' ORDER BY created_at, kind DESC",
    )
    assert decisions == [
        ("validator_reject", "title_present", 1, True),
        ("validator_reject", "summary_sentence", 1, True),
        ("validator_reject", "summary_sentence", 2, True),
        ("model_route", None, 3, False),
    ]
    item = rows(
        database_url,
        "SELECT item_id::text, kind, state, draft->>'title', flags FROM review_items "
        "WHERE entity_type = 'dummy'",
    )
    assert [(k, s, t, f) for i, k, s, t, f in item] == [
        ("build_dummy", "pending", "Domain of a function", [])
    ]
    assert item[0][0] == trace["item_id"]


def test_the_human_queue_is_worked_in_the_review_api(api: TestClient) -> None:
    with api:
        out = api.post(
            "/v1/build/dummy_card/run",
            json={"entity_id": "stubborn-1", "subject": "Mathematics"},
            headers=as_user(api, "admin-1"),
        ).json()
        faculty = as_user(api, "faculty-1")
        item = api.get(f"/v1/review/items/{out['item_id']}", headers=faculty).json()
        approve = api.post(
            f"/v1/review/items/{out['item_id']}/approve", json={"version": 1}, headers=faculty
        )
        bad_edit = api.post(
            f"/v1/review/items/{out['item_id']}/edit",
            json={"version": 1, "payload": {"title": "Fixed", "summary": "short"}},
            headers=faculty,
        )
        edit = api.post(
            f"/v1/review/items/{out['item_id']}/edit",
            json={
                "version": 1,
                "payload": {"title": "Fixed", "summary": "A faculty member wrote this one."},
            },
            headers=faculty,
        )

    assert (out["status"], len(out["attempts"])) == ("human", 3)
    assert [f["code"] for f in item["flags"]] == ["title_present", "summary_sentence"]
    assert item["source_ref"]["title"] == "Dummy source (B18)"
    assert (approve.status_code, approve.json()["code"]) == (422, "invalid_review")
    assert "summary_sentence" in bad_edit.json()["detail"]
    assert edit.json()["state"] == "edited"


def test_an_idempotency_key_runs_the_loop_once(api: TestClient, database_url: str) -> None:
    with api:
        keyed = {**as_user(api, "ops-1"), "Idempotency-Key": "run-1"}
        first = api.post("/v1/build/dummy_card/run", json=BODY, headers=keyed).json()
        replay = api.post("/v1/build/dummy_card/run", json=BODY, headers=keyed).json()
        other = api.post(
            "/v1/build/dummy_card/run", json={**BODY, "entity_id": "item-2"}, headers=keyed
        )

    assert replay == first  # the first run's trace, not a "skipped"
    assert rows(database_url, "SELECT count(*) FROM llm_calls WHERE entity_id = 'item-1'") == [(3,)]
    assert (other.status_code, other.json()["code"]) == (409, "idempotency_conflict")


def test_who_may_run_and_what_is_refused(api: TestClient, database_url: str) -> None:
    with api:
        faculty = as_user(api, "faculty-1")
        ops = as_user(api, "ops-1")
        by_faculty = api.post("/v1/build/dummy_card/run", json=BODY, headers=faculty)
        list_faculty = api.get("/v1/build/contracts", headers=faculty)
        anonymous = api.post("/v1/build/dummy_card/run", json=BODY)
        unknown = api.post("/v1/build/nothing/run", json=BODY, headers=ops)
        no_subject = api.post("/v1/build/dummy_card/run", json={"entity_id": "x"}, headers=ops)
        over_cap = api.post(
            "/v1/build/dummy_card/run", json={**BODY, "run_cap_usd": "0.0000001"}, headers=ops
        )

    assert (by_faculty.status_code, list_faculty.status_code, anonymous.status_code) == (
        403, 403, 401,
    )  # fmt: skip
    assert (unknown.status_code, unknown.json()["code"]) == (404, "not_found")
    assert no_subject.status_code == 422
    # A budget stop is not human work (decision 4): refused, and nothing is staged.
    assert (over_cap.status_code, over_cap.json()["code"]) == (402, "budget_exceeded")
    assert rows(database_url, "SELECT count(*) FROM review_items") == [(0,)]


def test_prod_registers_no_dummy_contract() -> None:
    prod = Settings.model_construct(
        gcp_project="p", database_url="postgresql://x@localhost/none", environment="prod"
    )
    app = create_app(prod)
    assert app.state.contracts == {}
    assert "build_dummy" not in app.state.review.kinds
    assert "/v1/build/{contract}/run" in app.openapi()["paths"]  # the route exists, empty
