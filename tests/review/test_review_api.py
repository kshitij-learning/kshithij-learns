"""The review queue over HTTP (B08): the exit (approve, edit and reject through the API), the
role matrix, versions, Idempotency-Key, errors and stats."""

import asyncio
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg_pool import AsyncConnectionPool

from kshitij.db import migrate
from kshitij.main import create_app
from kshitij.review.model import DUMMY_KINDS, Draft
from kshitij.review.queue import ReviewQueue
from tests.kernel.conftest import make_settings
from tools import dev_token

ROLES = {"faculty-1": "faculty", "ops-1": "ops", "admin-1": "admin", "worker-1": "worker"}


def submit_drafts(database_url: str, ids: list[str]) -> list[str]:
    async def go() -> list[str]:
        async with AsyncConnectionPool(database_url, min_size=1, max_size=1, open=False) as p:
            queue = ReviewQueue(p, dict(DUMMY_KINDS))
            return [
                str(
                    await queue.submit(
                        Draft(
                            kind="dummy",
                            subject="Mathematics",
                            entity_type="concept",
                            entity_id=k,
                            payload={"text": f"draft for {k}"},
                            submitted_by="system",
                            layer="dummy_b",
                            scope_type="node",
                            scope_id=k,
                            concept_id=k,
                        )
                    )
                )
                for k in ids
            ]

    return asyncio.run(go())


@pytest.fixture
def api(database_url: str, tmp_path: Path) -> tuple[TestClient, list[str]]:
    migrate.main(["upgrade", "head"])
    dev_token.init(tmp_path)
    with psycopg.connect(database_url, autocommit=True) as conn:
        for uid, role in ROLES.items():
            conn.execute(
                "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES (%s, %s, 't')",
                (uid, role),
            )
        conn.execute(
            "INSERT INTO students (student_id, name, auth_uid) "
            "VALUES (gen_random_uuid(), 'Asha', 'student-1')"
        )
    items = submit_drafts(database_url, ["K1", "K2", "K3"])
    client = TestClient(create_app(make_settings(tmp_path, database_url=database_url)))
    client.headers["X-Keys"] = str(tmp_path)
    return client, items


def as_user(client: TestClient, uid: str) -> dict[str, str]:
    minted = dev_token.mint(Path(client.headers["X-Keys"]), uid, "test-project")
    return {"Authorization": f"Bearer {minted}"}


def test_faculty_approve_edit_and_reject_through_the_api(
    api: tuple[TestClient, list[str]], database_url: str
) -> None:
    client, (k1, k2, k3) = api
    with client:
        faculty = as_user(client, "faculty-1")
        queue = client.get("/v1/review/items", headers=faculty).json()
        approved = client.post(
            f"/v1/review/items/{k1}/approve", json={"version": 1}, headers=faculty
        )
        edited = client.post(
            f"/v1/review/items/{k2}/edit",
            json={"version": 1, "payload": {"text": "clearer wording"}},
            headers=faculty,
        )
        rejected = client.post(
            f"/v1/review/items/{k3}/reject",
            json={"version": 1, "reason": "not in the syllabus", "reason_code": "off_syllabus"},
            headers=faculty,
        )
        detail = client.get(f"/v1/review/items/{k2}", headers=as_user(client, "ops-1")).json()
        left = client.get("/v1/review/items", headers=faculty).json()
        everything = client.get("/v1/review/items?state=all&limit=2", headers=faculty).json()
        stats = client.get("/v1/review/stats", headers=as_user(client, "admin-1")).json()

    assert [i["entity_id"] for i in queue["items"]] == ["K1", "K2", "K3"]
    assert (approved.status_code, approved.json()["state"], approved.json()["version"]) == (
        200,
        "approved",
        2,
    )
    assert (edited.json()["state"], edited.json()["final"]) == (
        "edited",
        {"text": "clearer wording"},
    )
    assert (rejected.json()["state"], rejected.json()["decided_by"]) == ("rejected", "faculty-1")
    assert [(a["action"], a["diff"]) for a in detail["actions"]] == [
        ("edit", [{"op": "replace", "path": "/text", "value": "clearer wording"}])
    ]
    assert (left["items"], left["next_cursor"]) == ([], None)
    assert len(everything["items"]) == 2
    assert everything["next_cursor"]
    (group,) = stats["queue"]
    assert (group["approved"], group["edited"], group["rejected"], group["approve_rate"]) == (
        1,
        1,
        1,
        "0.333",
    )
    assert group["rejected_by_code"] == {"off_syllabus": 1}
    assert [(r["actor"], r["actions"], r["active_hours"]) for r in stats["reviewers"]] == [
        ("faculty-1", 3, 1)
    ]
    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT scope_id, state FROM layer_status ORDER BY 1").fetchall() == [
            ("K1", "approved"),
            ("K2", "approved"),
            ("K3", "rejected"),
        ]


@pytest.mark.parametrize("uid", ["ops-1", "admin-1", "worker-1", "student-1"])
def test_only_faculty_can_act(api: tuple[TestClient, list[str]], uid: str) -> None:
    client, (k1, _, _) = api
    with client:
        headers = as_user(client, uid)
        responses = [
            client.post(f"/v1/review/items/{k1}/approve", json={"version": 1}, headers=headers),
            client.post(
                f"/v1/review/items/{k1}/edit",
                json={"version": 1, "payload": {"text": "x"}},
                headers=headers,
            ),
            client.post(
                f"/v1/review/items/{k1}/reject",
                json={"version": 1, "reason": "x", "reason_code": "other"},
                headers=headers,
            ),
        ]

    assert [r.status_code for r in responses] == [403, 403, 403]


@pytest.mark.parametrize(("uid", "status"), [("worker-1", 403), ("student-1", 403), (None, 401)])
def test_reads_need_faculty_ops_or_admin(
    api: tuple[TestClient, list[str]], uid: str | None, status: int
) -> None:
    client, (k1, _, _) = api
    with client:
        headers = as_user(client, uid) if uid else {}
        codes = {
            client.get(path, headers=headers).status_code
            for path in ("/v1/review/items", f"/v1/review/items/{k1}", "/v1/review/stats")
        }

    assert codes == {status}


def test_versions_idempotency_and_errors(api: tuple[TestClient, list[str]]) -> None:
    client, (k1, k2, _) = api
    unknown = "00000000-0000-0000-0000-000000000001"
    with client:
        faculty = as_user(client, "faculty-1")
        keyed = {**faculty, "Idempotency-Key": "approve-k1"}
        first = client.post(f"/v1/review/items/{k1}/approve", json={"version": 1}, headers=keyed)
        replay = client.post(f"/v1/review/items/{k1}/approve", json={"version": 1}, headers=keyed)
        other_body = client.post(
            f"/v1/review/items/{k1}/approve", json={"version": 2}, headers=keyed
        )
        again = client.post(f"/v1/review/items/{k1}/approve", json={"version": 2}, headers=faculty)
        stale = client.post(f"/v1/review/items/{k2}/approve", json={"version": 3}, headers=faculty)
        invalid = client.post(
            f"/v1/review/items/{k2}/edit",
            json={"version": 1, "payload": {"text": ""}},
            headers=faculty,
        )
        no_reason = client.post(
            f"/v1/review/items/{k2}/reject",
            json={"version": 1, "reason": "", "reason_code": "other"},
            headers=faculty,
        )
        no_code = client.post(
            f"/v1/review/items/{k2}/reject", json={"version": 1, "reason": "x"}, headers=faculty
        )
        bad_code = client.post(
            f"/v1/review/items/{k2}/reject",
            json={"version": 1, "reason": "x", "reason_code": "off_topic"},
            headers=faculty,
        )
        extra = client.post(
            f"/v1/review/items/{k2}/approve", json={"version": 1, "force": True}, headers=faculty
        )
        missing = client.post(
            f"/v1/review/items/{unknown}/approve", json={"version": 1}, headers=faculty
        )
        missing_get = client.get(f"/v1/review/items/{unknown}", headers=faculty)
        bad_state = client.get("/v1/review/items?state=open", headers=faculty)
        bad_cursor = client.get("/v1/review/items?cursor=garbage!", headers=faculty)
        bad_window = client.get("/v1/review/stats?from=2026-11-20&to=2026-11-01", headers=faculty)

    def summary(r: Any) -> tuple[int, str | None]:
        return r.status_code, r.json().get("code")

    assert first.json() == replay.json()  # the replay returns the item, not a conflict
    assert summary(other_body) == (409, "idempotency_conflict")
    assert summary(again) == (409, "review_conflict")
    assert summary(stale) == (409, "review_conflict")
    assert summary(invalid) == (422, "invalid_review")
    assert {no_reason.status_code, no_code.status_code, bad_code.status_code} == {422}
    assert extra.status_code == 422
    assert summary(missing) == summary(missing_get) == (404, "not_found")
    assert bad_state.status_code == 422
    assert summary(bad_cursor) == summary(bad_window) == (422, "invalid_query")


def test_bulk_approve_decides_each_item_on_its_own(
    api: tuple[TestClient, list[str]], database_url: str
) -> None:
    """B41 decision 1: one refusal (a stale version) leaves the others decided, and a replay
    decides nothing twice."""
    client, (k1, k2, k3) = api
    body = {
        "action": "approve",
        "items": [
            {"item_id": k1, "version": 1},
            {"item_id": k2, "version": 7},
            {"item_id": k3, "version": 1},
        ],
    }
    with client:
        faculty = as_user(client, "faculty-1")
        first = client.post("/v1/review/items/bulk", json=body, headers=faculty)
        replay = client.post("/v1/review/items/bulk", json=body, headers=faculty).json()

    assert first.status_code == 200, first.text
    out = first.json()
    assert (out["done"], out["refused"]) == (2, 1)
    assert [(r["ok"], r["code"]) for r in out["results"]] == [
        (True, None), (False, "review_conflict"), (True, None),
    ]  # fmt: skip
    assert out["results"][0]["item"]["state"] == "approved"
    assert "version 1, not 7" in out["results"][1]["detail"]
    assert (replay["done"], replay["refused"]) == (0, 3)
    with psycopg.connect(database_url) as conn:
        actions = conn.execute("SELECT count(*) FROM review_actions").fetchone()
        decisions = conn.execute(
            "SELECT count(*) FROM decision_log WHERE kind = 'review'"
        ).fetchone()
    assert (actions, decisions) == ((2,), (2,))  # one audit row and decision per item


def test_bulk_reject_carries_the_code_and_reason_to_every_item(
    api: tuple[TestClient, list[str]],
) -> None:
    client, (k1, k2, _) = api
    with client:
        faculty = as_user(client, "faculty-1")
        out = client.post(
            "/v1/review/items/bulk",
            json={
                "action": "reject",
                "items": [{"item_id": k1, "version": 1}, {"item_id": k2, "version": 1}],
                "reason": "both duplicate K3",
                "reason_code": "duplicate",
            },
            headers=faculty,
        ).json()
        detail = client.get(f"/v1/review/items/{k2}", headers=faculty).json()

    assert out["done"] == 2
    assert [(a["action"], a["reason_code"], a["reason"]) for a in detail["actions"]] == [
        ("reject", "duplicate", "both duplicate K3")
    ]


def test_bulk_refusals(api: tuple[TestClient, list[str]]) -> None:
    client, (k1, _, _) = api
    unknown = "00000000-0000-0000-0000-000000000001"
    one = [{"item_id": k1, "version": 1}]
    with client:
        faculty = as_user(client, "faculty-1")

        def bulk(body: dict[str, Any], headers: dict[str, str] = faculty) -> Any:
            return client.post("/v1/review/items/bulk", json=body, headers=headers)

        no_reason = bulk({"action": "reject", "items": one})
        twice = bulk({"action": "approve", "items": one + one})
        too_many = bulk({"action": "approve", "items": [{"item_id": unknown, "version": 1}] * 51})
        empty = bulk({"action": "approve", "items": []})
        edit = bulk({"action": "edit", "items": one})
        missing = bulk({"action": "approve", "items": [{"item_id": unknown, "version": 1}]})
        ops = bulk({"action": "approve", "items": one}, as_user(client, "ops-1"))
        admin = bulk({"action": "approve", "items": one}, as_user(client, "admin-1"))

    assert (no_reason.status_code, no_reason.json()["code"]) == (422, "invalid_review")
    assert (twice.status_code, twice.json()["code"]) == (422, "invalid_review")
    assert {too_many.status_code, empty.status_code, edit.status_code} == {422}
    assert [(r["ok"], r["code"]) for r in missing.json()["results"]] == [(False, "not_found")]
    assert (ops.status_code, admin.status_code) == (403, 403)
