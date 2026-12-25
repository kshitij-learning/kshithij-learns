"""Demo seed and reset (B45): idempotent seeding, reset back to the start state, only demo
students' rows touched, admin only, never in prod."""

from typing import Any

import psycopg
import pytest

from kshitij.demo import accounts, seed
from kshitij.kernel.config import Settings
from kshitij.main import create_app
from tests.practice.conftest import World, option

ASHA = "demo-student-asha"


def admin(world: World) -> dict[str, str]:
    with psycopg.connect(world.url, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO user_roles (auth_uid, role, granted_by) SELECT 'admin-1', 'admin', 't' "
            "WHERE NOT EXISTS (SELECT 1 FROM user_roles WHERE auth_uid = 'admin-1')"
        )
    return world.auth("admin-1")


def state(world: World) -> dict[str, Any]:
    """What the demo students hold: counts and Asha's gap."""
    rows = world.rows(
        "SELECT s.auth_uid, "
        "(SELECT count(*) FROM student_answers a WHERE a.student_id = s.student_id), "
        "(SELECT count(*) FROM probe_answers p WHERE p.student_id = s.student_id), "
        "(SELECT count(*) FROM chapter_tests t WHERE t.student_id = s.student_id "
        " AND t.finished_at IS NOT NULL), "
        "(SELECT count(*) FROM tutor_conversations c WHERE c.student_id = s.student_id), "
        "(SELECT round((posterior_alpha / (posterior_alpha + posterior_beta))::numeric, 4) "
        " || ' ' || confirmed_gap FROM student_gap_profiles g WHERE g.student_id = s.student_id) "
        "FROM students s WHERE s.demo ORDER BY 1"
    )
    roles = world.rows(
        "SELECT auth_uid, string_agg(role, ',' ORDER BY role) FROM user_roles "
        "WHERE auth_uid LIKE 'demo-%%' AND revoked_at IS NULL GROUP BY 1 ORDER BY 1"
    )
    return {"students": rows, "roles": roles}


def test_seeding_creates_the_accounts_and_ashas_history_once(world: World) -> None:
    auth = admin(world)
    first = world.client.post("/v1/demo/seed", headers=auth)
    assert first.status_code == 200, first.text
    after = state(world)
    second = world.client.post("/v1/demo/seed", headers=auth).json()

    assert [a["auth_uid"] for a in first.json()["accounts"]] == [
        "demo-student-asha", "demo-student-fresh", "demo-admin",
    ]  # fmt: skip
    assert first.json()["accounts"][0]["seeded"] == {
        "answers": 12, "probe_answers": 2, "chapter_tests": 1,
    }  # fmt: skip
    assert after["students"] == [
        (ASHA, 12, 2, 1, 0, "0.5862 true"),  # a confirmed gap, drawn from the cards
        ("demo-student-fresh", 0, 0, 0, 0, None),
    ]
    assert after["roles"] == [
        ("demo-admin", "admin,faculty,ops"),
        (ASHA, "student"),
        ("demo-student-fresh", "student"),
    ]
    assert all(a["seeded"] == {} for a in second["accounts"])  # idempotent
    assert state(world) == after


def test_reset_restores_the_start_state_and_touches_no_one_else(world: World, answer: Any) -> None:
    auth = admin(world)
    world.client.post("/v1/demo/seed", headers=auth)
    start = state(world)
    asha = world.rows("SELECT student_id FROM students WHERE auth_uid = %s", ASHA)[0][0]
    # The demo is used: a tutor conversation with a checkpoint, and an extra answer.
    with psycopg.connect(world.url, autocommit=True) as conn:
        conv = conn.execute(
            "INSERT INTO tutor_conversations (student_id) VALUES (%s) RETURNING conversation_id",
            (asha,),
        ).fetchone()
        assert conv is not None
        conn.execute(
            "INSERT INTO checkpoints (thread_id, checkpoint_id, checkpoint) VALUES (%s, 'x', '{}')",
            (str(conv[0]),),
        )
    # And a real student practises at the same time.
    mine = answer(question_id="FIX_Q01", option_label=option("FIX_Q01", "misconception"))
    assert mine.status_code == 201

    reply = world.client.post("/v1/demo/reset", headers=auth)

    assert reply.status_code == 200, reply.text
    removed = reply.json()["removed"]
    assert removed["tutor_conversations"] == 1
    assert removed["checkpoints"] == 1
    assert removed["student_answers"] == 12
    assert state(world) == start  # back to the seeded start
    assert world.rows(
        "SELECT count(*) FROM student_answers a JOIN students s USING (student_id) "
        "WHERE s.auth_uid = 'student-a'"
    ) == [(1,)]


def test_the_service_can_delete_only_demo_students_rows(world: World, answer: Any) -> None:
    answer(question_id="FIX_Q01", option_label=option("FIX_Q01", "misconception"))
    with psycopg.connect(world.url) as conn:
        conn.execute("SET LOCAL ROLE studio_api_role")
        conn.execute(
            "SELECT set_config('app.current_student_id', "
            "'00000000-0000-0000-0000-000000000000', true)"
        )
        gone = conn.execute("DELETE FROM student_answers RETURNING 1").fetchall()
        seen = conn.execute("SELECT count(*) FROM gap_evidence").fetchone()
    assert gone == []
    assert seen == (0,)


def test_only_an_admin_may_seed_or_reset(world: World) -> None:
    for path in ("/v1/demo/seed", "/v1/demo/reset", "/v1/demo/alert-drill/budget"):
        assert world.client.post(path, headers=world.auth("student-a")).status_code == 403
        assert world.client.post(path).status_code == 401


def test_the_demo_routes_do_not_exist_in_prod() -> None:
    # Built without validation: prod's other rules (Cloud Tasks, Google sign-in) are not
    # what this test is about, only whether the routes exist.
    prod = Settings.model_construct(
        gcp_project="p", database_url="postgresql://x@localhost/none", environment="prod"
    )
    paths = set(create_app(prod).openapi()["paths"])
    assert "/v1/practice/next" in paths
    assert not any(p.startswith("/v1/demo") for p in paths)
    staging = Settings.model_construct(
        gcp_project="p", database_url="postgresql://x@localhost/none", environment="staging"
    )
    assert "/v1/demo/reset" in create_app(staging).openapi()["paths"]


def test_the_accounts_command_creates_only_what_is_missing() -> None:
    calls: list[tuple[str, dict[str, Any]]] = []

    def post(url: str, body: dict[str, Any]) -> dict[str, Any]:
        calls.append((url, body))
        if url.endswith(":lookup"):
            return {"users": [{}]} if body["localId"] == ["demo-admin"] else {}
        return {}

    lines = accounts.ensure(
        post, "proj", {"demo-student-asha": "+16505550102", "demo-admin": "+16505550104"}
    )

    assert lines == [
        "demo-student-asha: created",
        "demo-student-fresh: no test number in the secret, skipped",
        "demo-admin: already present",
    ]
    created = [b for u, b in calls if u.endswith("/accounts")]
    assert created == [
        {
            "localId": "demo-student-asha",
            "phoneNumber": "+16505550102",
            "displayName": "Asha (demo)",
        }
    ]
    assert all(
        u.startswith("https://identitytoolkit.googleapis.com/v1/projects/proj/") for u, _ in calls
    )


def test_a_scripted_pick_that_does_not_exist_is_refused(world: World) -> None:
    import asyncio

    from kshitij.practice.content import ContentCache

    async def check() -> None:
        async with await psycopg.AsyncConnection.connect(world.url) as conn:
            q, _ = await ContentCache().question(conn, seed_version(world), "FIX_Q05")
            assert q is not None
            with pytest.raises(ValueError, match="no option"):
                seed.choice(q, "misconception:FIX.MIS.NONE")
            assert seed.choice(q, "right") == (q.key, None)
            assert seed.choice(q, "unmapped")[0] is not None

    asyncio.run(check())


def seed_version(world: World) -> str:
    return str(world.rows("SELECT version_id FROM content_versions WHERE fixture")[0][0])


def pending_demo_items(world: World) -> list[tuple[str, str]]:
    return world.rows(
        "SELECT entity_id, state FROM review_items WHERE kind = 'demo_review' "
        "AND state = 'pending' ORDER BY entity_id"
    )


def test_the_studio_drafts_are_staged_once_and_staged_again_by_reset(world: World) -> None:
    """B41 decision 3: eight drafts from the pinned version's misconception cards; seeding
    twice stages nothing more; after faculty decide some, reset puts them back in the queue
    and keeps the decisions."""
    auth = admin(world)
    first = world.client.post("/v1/demo/seed", headers=auth).json()
    second = world.client.post("/v1/demo/seed", headers=auth).json()
    staged = pending_demo_items(world)

    assert (first["review_items_staged"], second["review_items_staged"]) == (8, 0)
    assert [e for e, _ in staged] == [  # the version's first eight misconception options
        "FIX_Q01:A", "FIX_Q01:B", "FIX_Q02:A", "FIX_Q03:A",
        "FIX_Q03:B", "FIX_Q04:B", "FIX_Q06:A", "FIX_Q07:A",
    ]  # fmt: skip

    faculty = world.auth("demo-admin")  # the demo admin holds the faculty role
    items = world.client.get("/v1/review/items?kind=demo_review", headers=faculty).json()["items"]
    by_entity = {i["entity_id"]: i for i in items}
    done = world.client.post(
        f"/v1/review/items/{by_entity['FIX_Q01:A']['item_id']}/approve",
        json={"version": 1},
        headers=faculty,
    )
    incomplete = by_entity["FIX_Q07:A"]
    refused = world.client.post(
        f"/v1/review/items/{incomplete['item_id']}/approve", json={"version": 1}, headers=faculty
    )
    edited = world.client.post(
        f"/v1/review/items/{incomplete['item_id']}/edit",
        json={"version": 1, "payload": {**incomplete["draft"], "why_held": "It looks familiar."}},
        headers=faculty,
    )
    reset = world.client.post("/v1/demo/reset", headers=auth).json()

    assert done.status_code == 200, done.text
    assert incomplete["flags"][0]["code"] == "why_held_missing"
    assert incomplete["source_ref"]["highlight"] == "A"
    assert (refused.status_code, refused.json()["code"]) == (422, "invalid_review")
    assert "why_held" in refused.json()["detail"]
    assert edited.json()["state"] == "edited"
    assert reset["review_items_staged"] == 2
    assert len(pending_demo_items(world)) == 8
    assert world.rows(
        "SELECT state, count(*) FROM review_items WHERE kind = 'demo_review' "
        "AND state <> 'pending' GROUP BY 1 ORDER BY 1"
    ) == [("approved", 1), ("edited", 1)]  # the audit trail keeps what was decided


def test_the_demo_drafts_validator(world: World) -> None:
    import asyncio

    from kshitij.demo.review import DEMO_KINDS, drafts, validate
    from kshitij.review.queue import ReviewQueue

    async def first() -> dict[str, Any]:
        from psycopg_pool import AsyncConnectionPool

        async with AsyncConnectionPool(world.url, open=False) as pool:
            return (await drafts(ReviewQueue(pool, dict(DEMO_KINDS)), seed_version(world)))[
                0
            ].payload

    complete = asyncio.run(first())
    assert validate(complete) == []
    assert validate({**complete, "why_held": complete["statement"]}) == [
        "why_held: must not restate the statement"
    ]
    assert validate({}) == [
        f"{name}: a non-empty string is required"
        for name in ("question_id", "option_label", "misconception_id", "statement", "why_held")
    ]


def test_prod_registers_no_demo_review_kind() -> None:
    prod = Settings.model_construct(
        gcp_project="p", database_url="postgresql://x@localhost/none", environment="prod"
    )
    dev = Settings.model_construct(
        gcp_project="p", database_url="postgresql://x@localhost/none", environment="dev"
    )
    assert "demo_review" not in create_app(prod).state.review.kinds
    assert "demo_review" in create_app(dev).state.review.kinds


def test_an_admin_can_set_off_an_alert_drill(world: World) -> None:
    auth = admin(world)
    drill = "/v1/demo/alert-drill"
    done = world.client.post(f"{drill}/breaker-open", headers=auth)
    assert done.json() == {"alert": "breaker-open", "events": 5}
    assert world.client.post(f"{drill}/nonsense", headers=auth).status_code == 422
