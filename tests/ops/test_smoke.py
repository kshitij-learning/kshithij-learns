"""The smoke test and the B09 exit demo (B09), driven against the real app in-process with
its local queue, a migrated database seeded by `demo_seed`, and a dev-signed token."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from kshitij.db import demo_seed, migrate
from kshitij.main import create_app
from kshitij.ops.smoke import (
    Reply,
    SmokeFailed,
    demo,
    demo_reset,
    graph,
    graph_lock,
    paper,
    smoke,
    transcribe,
    tutor,
    web,
)
from tests.kernel.conftest import make_settings
from tools import dev_token


def adapter(client: TestClient) -> Any:
    def call(method: str, path: str, body: dict[str, Any] | None, headers: dict[str, str]) -> Reply:
        response = client.request(method, path, json=body, headers=headers)
        return Reply(response.status_code, response.json(), dict(response.headers))

    return call


@pytest.fixture
def app(database_url: str, tmp_path: Path) -> tuple[TestClient, dict[str, str], str]:
    migrate.main(["upgrade", "head"])
    dev_token.init(tmp_path)
    with psycopg.connect(database_url, autocommit=True) as conn:
        assert demo_seed.seed(conn) == 3
        assert demo_seed.seed(conn) == 0  # idempotent
        for role in ("ops", "admin"):
            conn.execute(
                "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES ('smoke', %s, 't')",
                (role,),
            )
    client = TestClient(create_app(make_settings(tmp_path, database_url=database_url)))
    token = dev_token.mint(tmp_path, "smoke", "test-project")
    return client, {"Authorization": f"Bearer {token}"}, database_url


def test_the_demo_locks_the_manifest_and_runs_the_dummy_pipeline(
    app: tuple[TestClient, dict[str, str], str], capsys: pytest.CaptureFixture[str]
) -> None:
    client, auth, _ = app
    with client:
        run = demo(adapter(client), auth, timeout=20, poll=0.05)

    assert (run["state"], run["steps"]) == ("succeeded", {"succeeded": 9})
    out = capsys.readouterr().out
    assert '"step": "lock"' in out
    assert '"traceparent": "00-' in out  # every reply names its trace


def test_smoke_fails_without_the_roles_or_with_a_bad_reply(
    app: tuple[TestClient, dict[str, str], str],
) -> None:
    client, auth, database_url = app
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute(
            "UPDATE user_roles SET revoked_at = now(), revoked_by = 't' WHERE role = 'admin'"
        )
    with client:
        with pytest.raises(SmokeFailed, match="lacks ops and admin"):
            smoke(adapter(client), auth, "FIX.MAT.FUNC")
        with pytest.raises(SmokeFailed, match="expected 200, got 401"):
            smoke(adapter(client), {})


def test_the_demo_reports_a_run_that_does_not_succeed() -> None:
    replies = iter(
        [
            Reply(200, {"status": "ready", "content_versions": []}, {}),
            Reply(200, {"roles": ["ops", "admin"]}, {}),
            Reply(200, {"nodes": 3}, {}),
            Reply(201, {"run_id": "r1", "state": "running"}, {}),
            Reply(200, {"run_id": "r1", "state": "blocked"}, {}),
        ]
    )
    with pytest.raises(SmokeFailed, match="ended blocked"):
        demo(lambda *_: next(replies), {}, timeout=5, poll=0)

    stuck = iter(
        [
            *[Reply(200, {"roles": ["ops", "admin"]}, {})] * 3,
            Reply(201, {"run_id": "r2", "state": "running"}, {}),
        ]
    )
    with pytest.raises(SmokeFailed, match="still running"):
        demo(
            lambda *_: next(stuck, Reply(200, {"run_id": "r2", "state": "running"}, {})),
            {},
            timeout=0,
            poll=0,
        )


def test_the_seed_refuses_outside_dev(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], database_url: str
) -> None:
    monkeypatch.setenv("DEPLOY_ENVIRONMENT", "prod")
    assert demo_seed.main() == 2
    migrate.main(["upgrade", "head"])
    monkeypatch.setenv("DEPLOY_ENVIRONMENT", "dev")
    assert demo_seed.main() == 0
    assert (
        capsys.readouterr().out.splitlines()[-1] == "demo manifest: 3 new nodes, 0 already present"
    )


def test_where_content_is_pinned_the_smoke_test_plays_the_practice_loop(
    database_url: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from kshitij.content import fixture

    migrate.main(["upgrade", "head"])
    dev_token.init(tmp_path)
    with psycopg.connect(database_url, autocommit=True) as conn:
        fixture.load(conn, fixture.read_spec(), "owner")
        demo_seed.student(conn, "smoke", "Smoke", "t")
        for role in ("ops", "admin"):
            conn.execute(
                "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES ('smoke', %s, 't')",
                (role,),
            )
    settings = make_settings(
        tmp_path, database_url=database_url, content_version="fixture-functions-domain-v2"
    )
    auth = {"Authorization": f"Bearer {dev_token.mint(tmp_path, 'smoke', 'test-project')}"}
    with TestClient(create_app(settings)) as client:
        smoke(adapter(client), auth, "FIX.MAT.FUNC")

    out = capsys.readouterr().out
    assert out.count('"step": "answer"') == 4  # FIX_Q01 has four options
    assert '"step": "report"' in out
    assert '"step": "probe"' in out  # B31: the card's probe moves the gap profile
    assert '"step": "gaps"' in out


def practice_replies(answers: list[dict[str, Any]], report: dict[str, Any], *more: Reply) -> Any:
    replies = iter(
        [
            Reply(200, {"status": "ready", "content_versions": ["v1"]}, {}),
            Reply(200, {"roles": ["ops", "admin", "student"]}, {}),
            Reply(
                200,
                {"question": {"question_id": "Q", "options": [{"label": "A"}, {"label": "B"}]}},
                {},
            ),
            *(Reply(201, a, {}) for a in answers),
            Reply(200, report, {}),
            *more,
        ]
    )
    return lambda *_: next(replies)


@pytest.mark.parametrize(
    ("answers", "report"),
    [
        # a right answer with a card
        ([{"answer_id": 1, "is_correct": True, "card": {}}], {}),
        # no option is right
        (
            [{"answer_id": 1, "is_correct": False, "card": {"c": 1}}] * 2,
            {"card": {"c": 1}},
        ),
        # the report shows another card
        (
            [
                {"answer_id": 1, "is_correct": False, "card": {"c": 1}},
                {"answer_id": 2, "is_correct": True, "card": None},
            ],
            {"card": {"c": 2}},
        ),
    ],
)
def test_the_practice_check_fails_on_a_wrong_loop(
    answers: list[dict[str, Any]], report: dict[str, Any]
) -> None:
    with pytest.raises(SmokeFailed):
        smoke(practice_replies(answers, report), {})


PROBED: list[dict[str, Any]] = [
    {"answer_id": 1, "is_correct": False, "card": {"probe": {"probe_id": 4, "correct_label": "B"}}},
    {"answer_id": 2, "is_correct": True, "card": None},
]


@pytest.mark.parametrize(
    "more",
    [
        # the right probe answer is marked wrong
        [Reply(201, {"is_correct": False, "gaps": [{"concept_id": "C"}]}, {})],
        # the probe moved no gap
        [Reply(201, {"is_correct": True, "gaps": []}, {})],
        # the gap profile does not show the probe as the latest evidence
        [
            Reply(
                201, {"is_correct": True, "probe_answer_id": 9, "gaps": [{"concept_id": "C"}]}, {}
            ),
            Reply(200, {"gaps": [{"evidence": [{"probe_answer_id": 8}]}]}, {}),
        ],
        [
            Reply(
                201, {"is_correct": True, "probe_answer_id": 9, "gaps": [{"concept_id": "C"}]}, {}
            ),
            Reply(200, {"gaps": []}, {}),
        ],
    ],
)
def test_the_probe_check_fails_when_the_gap_does_not_move(more: list[Reply]) -> None:
    with pytest.raises(SmokeFailed):
        smoke(practice_replies(PROBED, {"card": PROBED[0]["card"]}, *more), {})


def test_demo_students_are_seeded_once_and_never_in_prod(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], database_url: str
) -> None:
    migrate.main(["upgrade", "head"])
    monkeypatch.setenv("DEPLOY_ENVIRONMENT", "prod")
    assert demo_seed.main(["student", "s-1"]) == 2
    monkeypatch.setenv("DEPLOY_ENVIRONMENT", "staging")
    assert demo_seed.main(["student", "s-1", "--name", "Asha"]) == 0
    assert demo_seed.main(["student", "s-1"]) == 0

    lines = capsys.readouterr().out.splitlines()
    assert lines[-2].endswith("for s-1: created")
    assert lines[-1].endswith("for s-1: already present")
    with psycopg.connect(database_url) as conn:
        assert conn.execute(
            "SELECT s.name, count(r.*) FROM students s JOIN user_roles r USING (auth_uid) "
            "WHERE r.role = 'student' GROUP BY 1"
        ).fetchall() == [("Asha", 1)]


def stream(*events: tuple[str, dict[str, Any]]) -> str:
    return "".join(f"event: {e}\ndata: {json.dumps(d)}\n\n" for e, d in events)


@pytest.mark.parametrize("outcome", ["answered", "declined"])
def test_the_tutor_check_passes_on_an_answer_or_a_decline(outcome: str) -> None:
    body = stream(("conversation", {"conversation_id": "c"}), ("done", {"outcome": outcome}))
    assert tutor(lambda *_: Reply(200, body, {}), {})["outcome"] == outcome


@pytest.mark.parametrize(
    "reply",
    [
        Reply(200, stream(("done", {"outcome": "fallback"})), {}),
        Reply(200, stream(("error", {"code": "internal"})), {}),
        Reply(404, {"detail": "Not Found"}, {}),
    ],
)
def test_the_tutor_check_fails_on_anything_else(reply: Reply) -> None:
    with pytest.raises(SmokeFailed):
        tutor(lambda *_: reply, {})


def test_the_demo_reset_checks_the_start_state() -> None:
    good = {
        "accounts": [
            {"auth_uid": "demo-student-asha", "seeded": {"answers": 13}},
            {"auth_uid": "demo-admin", "seeded": {}},
        ],
        "removed": {},
    }
    assert demo_reset(lambda *_: Reply(200, good, {}), {}) == good
    empty: dict[str, Any] = {"accounts": [], "removed": {}}
    with pytest.raises(SmokeFailed):
        demo_reset(lambda *_: Reply(200, empty, {}), {})
    with pytest.raises(SmokeFailed):
        demo_reset(lambda *_: Reply(403, good, {}), {})


def test_the_graph_command_runs_a_pass_four_chapters_at_a_time(
    app: tuple[TestClient, dict[str, str], str], capsys: pytest.CaptureFixture[str]
) -> None:
    client, auth, _ = app
    sent: list[dict[str, Any] | None] = []

    with client:
        real: Callable[..., Reply] = adapter(client)

        def call(
            method: str, path: str, body: dict[str, Any] | None, headers: dict[str, str]
        ) -> Reply:
            if method == "POST":
                sent.append(body)
            return real(method, path, body, headers)

        report = graph(call, auth, "Chemistry", "hierarchy", "0.5")
        with pytest.raises(SmokeFailed, match="the pass is one of"):
            graph(call, auth, "Chemistry", "everything")
        with pytest.raises(SmokeFailed, match="graph edges: 409"):
            graph(call, auth, "Chemistry", "edges")

    assert [len(b["chapters"]) for b in sent[:6] if b] == [4, 4, 4, 4, 4, 1]
    assert {b["run_cap_usd"] for b in sent if b} == {"0.5", "1"}
    assert {c["state"] for c in report["chapters"]} == {"pending"}
    out = capsys.readouterr().out
    assert '"entity": "CHE.S_P_BLOCK"' in out
    assert '"status": "staged"' in out


def test_the_graph_lock_command_prints_the_gate(
    app: tuple[TestClient, dict[str, str], str], capsys: pytest.CaptureFixture[str]
) -> None:
    client, auth, _ = app
    with client, pytest.raises(SmokeFailed, match="graph lock: 409"):
        graph_lock(adapter(client), auth, "Chemistry")
    out = capsys.readouterr().out
    assert "gate_not_met" in out
    assert "chapters not approved" in out

    locked = {"locked": True, "concepts": 3, "edges": 2, "ext_nodes": 1}

    def ok(method: str, path: str, body: dict[str, Any] | None, headers: dict[str, str]) -> Reply:
        assert (method, path, body) == ("POST", "/v1/graph/Mathematics/lock", None)
        return Reply(200, locked, {})

    assert graph_lock(ok, auth, "Mathematics") == locked
    assert '"locked": true' in capsys.readouterr().out


def test_clear_removes_the_dummy_manifest_and_its_lock(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], database_url: str
) -> None:
    migrate.main(["upgrade", "head"])
    monkeypatch.setenv("DEPLOY_ENVIRONMENT", "prod")
    assert demo_seed.main(["clear", "--apply"]) == 2
    assert capsys.readouterr().out.startswith("refused:")
    monkeypatch.setenv("DEPLOY_ENVIRONMENT", "dev")
    with psycopg.connect(database_url, autocommit=True) as conn:
        demo_seed.seed(conn)
        conn.execute("INSERT INTO manifest_locks (subject, locked_by) VALUES ('Mathematics', 't')")
        conn.execute(
            "INSERT INTO layer_status (scope_type, scope_id, layer, state, updated_by) "
            "VALUES ('node', 'K1', 'dummy_a', 'approved', 't')"
        )
    assert demo_seed.main(["clear"]) == 0  # dry run
    assert capsys.readouterr().out.strip() == (
        "demo manifest clear (dry run, rolled back): "
        "the Mathematics lock 1, layer rows 1, manifest rows 3, nodes 3"
    )
    with psycopg.connect(database_url, autocommit=True) as conn:
        assert conn.execute("SELECT count(*) FROM node_manifest").fetchone() == (3,)
    assert demo_seed.main(["clear", "--apply"]) == 0
    assert (
        capsys.readouterr().out.strip().endswith("lock 1, layer rows 1, manifest rows 3, nodes 3")
    )
    with psycopg.connect(database_url, autocommit=True) as conn:
        for table in ("manifest_locks", "layer_status", "node_manifest"):
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,), table  # noqa: S608
        assert conn.execute(
            "SELECT count(*) FROM concept_nodes WHERE concept_id IN ('K1', 'K2', 'K3')"
        ).fetchone() == (0,)
    assert demo_seed.main(["clear", "--apply"]) == 0  # nothing left: a no-op


def test_clear_keeps_a_lock_over_real_nodes(database_url: str) -> None:
    migrate.main(["upgrade", "head"])
    with psycopg.connect(database_url, autocommit=True) as conn:
        demo_seed.seed(conn)
        conn.execute(
            "INSERT INTO concept_nodes (concept_id, subject, level, name) "
            "VALUES ('MAT.SETS', 'Mathematics', 2, 'Sets')"
        )
        conn.execute(
            "INSERT INTO node_manifest (concept_id, subject, chapter, topic_group) "
            "VALUES ('MAT.SETS', 'Mathematics', 'Sets', 'MAT.SETS')"
        )
        conn.execute("INSERT INTO manifest_locks (subject, locked_by) VALUES ('Mathematics', 't')")
        counts = demo_seed.clear(conn, apply=True)
        assert counts["the Mathematics lock"] == 0
        assert conn.execute("SELECT count(*) FROM manifest_locks").fetchone() == (1,)


def test_the_paper_and_transcribe_commands(
    app: tuple[TestClient, dict[str, str], str], capsys: pytest.CaptureFixture[str]
) -> None:
    from tests.papers.test_papers_api import extract_fixture, fake_pdf
    from tests.papers.test_transcription_api import Tools

    client, auth, _ = app
    client.app.state.intake.extract = extract_fixture  # type: ignore[attr-defined]
    client.app.state.transcriber.tools = Tools()  # type: ignore[attr-defined]
    root = client.app.state.intake.store.root  # type: ignore[attr-defined]
    (root / "incoming").mkdir(parents=True, exist_ok=True)
    (root / "incoming" / "4s2.pdf").write_bytes(fake_pdf("JEE_APR26_4S2"))
    uri = (root / "incoming" / "4s2.pdf").resolve().as_uri()

    with client:
        call = adapter(client)
        assert paper(call, auth, uri) == "JEE_APR26_4S2"
        assert paper(call, auth, uri) == "JEE_APR26_4S2"  # the same file again
        state = transcribe(call, auth, "JEE_APR26_4S2", "0.5")
        again = transcribe(call, auth, "JEE_APR26_4S2")
        with pytest.raises(SmokeFailed, match="transcribe Mathematics: 404"):
            transcribe(call, auth, "NOPE")
        with pytest.raises(SmokeFailed, match="paper import"):
            paper(call, auth, uri.replace("4s2", "missing"))

    assert [s["state"] for s in state["subjects"]] == ["pending"] * 3
    assert again == state
    out = capsys.readouterr().out
    assert '"subject": "Physics", "status": "staged"' in out
    assert '"reason": "pending"' in out


def test_transcribe_asks_again_while_a_subject_comes_back_partial(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The API's time budget can end a request with a subject `partial`; the runner asks
    again (finished calls replay from the cache) and gives up after ROUNDS requests."""

    def subject_run(name: str, status: str) -> dict[str, Any]:
        return {
            "subject": name,
            "status": status,
            "reason": "",
            "flagged": 0,
            "failed": 0,
            "cost_usd": "0",
            "chunks": [],
        }

    def calls(partials: int) -> tuple[Callable[..., Reply], list[str]]:
        asked: list[str] = []

        def call(method: str, path: str, body: Any, auth: dict[str, str]) -> Reply:
            if method == "GET":
                return Reply(200, {"subjects": []}, {})
            name = body["subjects"][0]
            asked.append(name)
            status = (
                "partial" if name == "Chemistry" and asked.count(name) <= partials else "staged"
            )
            return Reply(200, {"subjects": [subject_run(name, status)]}, {})

        return call, asked

    call, asked = calls(partials=2)
    assert transcribe(call, {}, "P") == {"subjects": []}
    assert asked == ["Mathematics", "Physics", "Chemistry", "Chemistry", "Chemistry"]
    assert capsys.readouterr().out.count('"status": "partial"') == 2

    stuck, _ = calls(partials=99)
    with pytest.raises(SmokeFailed, match="transcribe Chemistry: still partial after 8 requests"):
        transcribe(stuck, {}, "P")

    # the job itself is stopped at 600 s: no new request once its budget is spent
    ticks = iter([0.0, 0.0, 0.0, 0.0, 200.0, 400.0])
    slow, asked_slow = calls(partials=99)
    with pytest.raises(SmokeFailed, match="Chemistry: out of job time; execute the job again"):
        transcribe(slow, {}, "P", clock=lambda: next(ticks))
    assert asked_slow == ["Mathematics", "Physics", "Chemistry", "Chemistry"]


def test_the_corpus_run_loads_what_it_can_reports_the_rest_and_resumes(
    app: tuple[TestClient, dict[str, str], str], capsys: pytest.CaptureFixture[str]
) -> None:
    """B16: two papers through B11-B15. A missing file fails on its own and the next paper
    still loads; a paper without a key is `none`; Mathematics waits for the graph lock;
    subjects wait for faculty. Approving one and running again resumes: the approved
    questions are hashed and embedded, nothing is transcribed twice."""
    from kshitij.ops.corpus import corpus
    from tests.papers.test_papers_api import extract_fixture, fake_pdf
    from tests.papers.test_transcription_api import Tools

    client, auth, url = app
    client.app.state.intake.extract = extract_fixture  # type: ignore[attr-defined]
    client.app.state.transcriber.tools = Tools()  # type: ignore[attr-defined]
    root = client.app.state.intake.store.root  # type: ignore[attr-defined]
    (root / "incoming").mkdir(parents=True, exist_ok=True)
    uris = []
    for name in ("JEE_APR26_4S2", "JEE_APR26_5S1"):
        (root / "incoming" / f"{name}.pdf").write_bytes(fake_pdf(name))
        uris.append((root / "incoming" / f"{name}.pdf").resolve().as_uri())
    missing = uris[0].replace("4S2", "6S2")

    with client:
        call = adapter(client)
        first = corpus(call, auth, [uris[0], missing, uris[1]])
        provider = client.app.state.gateway.provider  # type: ignore[attr-defined]
        calls = len(provider.requests)
        with psycopg.connect(url, autocommit=True) as conn:
            conn.execute(
                "INSERT INTO user_roles (auth_uid, role, granted_by) "
                "VALUES ('smoke', 'faculty', 't')"
            )
        items = call("GET", "/v1/review/items?kind=paper_subject&state=pending", None, auth).body
        physics = next(i for i in items["items"] if i["entity_id"] == "JEE_APR26_4S2:Physics")
        approved = call(
            "POST",
            f"/v1/review/items/{physics['item_id']}/approve",
            {"version": physics["version"]},
            auth,
        )
        second = corpus(call, auth, uris)
        calls_again = len(provider.requests) - calls

    assert first["papers"] == 3
    assert first["loaded"] == 2
    assert first["failed"] == [missing]
    assert first["keyed"] == 0
    assert first["approved_questions"] == 0
    assert len(first["awaiting_review"]) == 6
    assert first["corpus_papers"] == 2  # the missing file is not in the corpus
    assert first["risk"] == "only 2 papers in the corpus: L5 depth is at risk before B23"
    assert approved.status == 200, approved.body
    assert second["approved_questions"] == 25
    assert calls_again == 0  # every subject was pending or approved: no transcription
    out = capsys.readouterr().out
    assert '"mapping": "waiting for the graph lock"' in out
    assert '"key": "none"' in out


def test_the_intake_commands_call_their_routes() -> None:
    from kshitij.ops.smoke import intake

    seen: list[tuple[str, str, Any]] = []

    def call(method: str, path: str, body: Any, auth: dict[str, str]) -> Reply:
        seen.append((method, path, body))
        return Reply(200, {"ok": True}, {})

    intake("dedupe", call, {}, [])
    intake("dedupe", call, {}, ["P1"])
    intake("calibrate", call, {}, ["P1", "P2"])
    intake("map", call, {}, ["Mathematics", "P1", "0.5"])
    assert seen == [
        ("POST", "/v1/dedupe/run", None),
        ("POST", "/v1/dedupe/run", {"paper_id": "P1"}),
        ("POST", "/v1/dedupe/calibrate", {"paper_ids": ["P1", "P2"]}),
        (
            "POST",
            "/v1/mapping/run",
            {"subject": "Mathematics", "paper_id": "P1", "run_cap_usd": "0.5"},
        ),
    ]
    for command in ("corpus", "calibrate", "map"):
        with pytest.raises(SmokeFailed, match=f"{command} needs"):
            intake(command, call, {}, [])


def test_the_corpus_run_stops_when_the_job_is_out_of_time() -> None:
    from kshitij.ops.corpus import OutOfTime, corpus

    ticks = iter([0.0, 500.0])

    def call(method: str, path: str, body: Any, auth: dict[str, str]) -> Reply:
        raise AssertionError("no request once out of time")

    with pytest.raises(OutOfTime, match="execute the job again"):
        corpus(call, {}, ["gs://b/p.pdf"], clock=lambda: next(ticks))


def test_the_key_command_prints_a_line_per_paper_and_fails_on_a_refusal(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from kshitij.ops.smoke import intake

    report = {"version": 1, "matched": [1, 2], "missing": [3], "dropped": [], "invalid": []}
    body = {
        "source": "NTA key k.pdf",
        "lines": 3,
        "unmatched": 0,
        "unusual": [],
        "papers": [
            {"paper_id": "P", "status": "stored", "report": report | {"joined": 0, "awaiting": [1]}}
        ],
    }
    replies = iter([Reply(200, body, {}), Reply(404, {"code": "not_found"}, {})])

    def call(method: str, path: str, sent: Any, auth: dict[str, str]) -> Reply:
        assert (method, path, sent) == ("POST", "/v1/answer-keys/import", {"uri": "gs://b/k.pdf"})
        return next(replies)

    assert intake("key", call, {}, ["gs://b/k.pdf"]) == body
    with pytest.raises(SmokeFailed, match="key: expected 200, got 404"):
        intake("key", call, {}, ["gs://b/k.pdf"])
    with pytest.raises(SmokeFailed, match="key needs URI"):
        intake("key", call, {}, [])
    out = capsys.readouterr().out
    assert '"paper_id": "P"' in out
    assert '"matched": 2' in out
    assert '"awaiting_approval": 1' in out


def test_the_layer_command_prints_a_line_per_concept_and_fails_on_a_refusal(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from kshitij.ops.smoke import layer

    concept = {"concept_id": "MAT.C.T.A", "status": "staged", "reason": "", "item_id": "i",
               "attempts": 1, "flags": [{"code": "no_evidence"}], "cost_usd": "0.01"}  # fmt: skip
    body = {"concepts": [concept, {**concept, "status": "skipped", "flags": []}],
            "cost_usd": "0.01"}  # fmt: skip
    replies = iter([Reply(200, body, {}), Reply(409, {"code": "not_locked"}, {})])

    def call(method: str, path: str, sent: Any, auth: dict[str, str]) -> Reply:
        assert (method, path) == ("POST", "/v1/layers/L1/generate")
        assert sent == {"scope_id": "MAT.C", "run_cap_usd": "1"}
        return next(replies)

    assert layer(call, {}, "L1", "MAT.C") == body
    with pytest.raises(SmokeFailed, match="layer L1: expected 200, got 409"):
        layer(call, {}, "L1", "MAT.C")
    out = capsys.readouterr().out
    assert '"flags": ["no_evidence"]' in out
    assert '"concepts": {"staged": 1, "skipped": 1}' in out


def test_the_vocabulary_command_prints_the_proposal_and_fails_on_a_refusal(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from kshitij.ops.smoke import vocabulary

    body = {"subject": "Mathematics", "version": 1, "new_tokens": ["a_b", "c_d"],
            "status": "staged", "reason": "", "item_id": "i", "attempts": 1,
            "cost_usd": "0.01"}  # fmt: skip
    replies = iter([Reply(200, body, {}), Reply(409, {"code": "l9_not_approved"}, {})])

    def call(method: str, path: str, sent: Any, auth: dict[str, str]) -> Reply:
        assert (method, path) == ("POST", "/v1/vocabulary/lock")
        assert sent == {"scope_id": "MAT.C", "run_cap_usd": "0.1"}
        return next(replies)

    assert vocabulary(call, {}, "MAT.C") == body
    with pytest.raises(SmokeFailed, match="vocabulary: expected 200, got 409"):
        vocabulary(call, {}, "MAT.C")
    out = capsys.readouterr().out
    assert '"new_tokens": 2' in out
    assert "l9_not_approved" in out


def test_the_bakeoff_commands_post_to_their_routes(capsys: pytest.CaptureFixture[str]) -> None:
    from kshitij.ops.smoke import bakeoff

    arm = {"concept_id": "MAT.C.A", "label": "A", "status": "staged", "attempts": 1,
           "item_id": "i"}  # fmt: skip
    started = {"run_id": "L5-MAT.C-1", "arms": [arm], "cost_usd": "0.2", "rule": "r"}
    sent: list[tuple[str, Any]] = []

    def call(method: str, path: str, body: Any, auth: dict[str, str]) -> Reply:
        sent.append((path, body))
        if path.endswith("/score"):
            return Reply(409, {"code": "not_judged"}, {})
        return Reply(200, started if path == "/v1/l5/bakeoff" else {"ok": 1}, {})

    assert bakeoff(call, {}, "bakeoff", ["MAT.C", "3"]) == started
    assert bakeoff(call, {}, "bakeoff-promote", ["L5-MAT.C-1"]) == {"ok": 1}
    assert bakeoff(call, {}, "legacy", ["gs://b/x.csv", "Mathematics", "MAT.C"]) == {"ok": 1}
    with pytest.raises(SmokeFailed, match="bakeoff-score: expected 200, got 409"):
        bakeoff(call, {}, "bakeoff-score", ["L5-MAT.C-1"])
    for command, args in (("bakeoff", []), ("legacy", ["x"]), ("bakeoff-recall", [])):
        with pytest.raises(SmokeFailed, match="needs"):
            bakeoff(call, {}, command, args)
    assert sent == [
        ("/v1/l5/bakeoff", {"scope_id": "MAT.C", "run_cap_usd": "3"}),
        ("/v1/l5/bakeoff/L5-MAT.C-1/promote", {}),
        ("/v1/eval/legacy-bank/import",
         {"uri": "gs://b/x.csv", "subject": "Mathematics", "scope_id": "MAT.C"}),
        ("/v1/l5/bakeoff/L5-MAT.C-1/score", {}),
    ]  # fmt: skip
    out = capsys.readouterr().out
    assert '"run_id": "L5-MAT.C-1"' in out
    assert "not_judged" in out


def test_the_bakeoff_read_and_void_commands(capsys: pytest.CaptureFixture[str]) -> None:
    from kshitij.ops.smoke import bakeoff

    run = {"run_id": "L5-MAT.C-1", "voided": False}
    sent: list[tuple[str, str, Any]] = []

    def call(method: str, path: str, body: Any, auth: dict[str, str]) -> Reply:
        sent.append((method, path, body))
        return Reply(200, [run] if "?" in path else run, {})

    assert bakeoff(call, {}, "bakeoff-runs", ["MAT.C"]) == [run]
    assert bakeoff(call, {}, "bakeoff-read", ["L5-MAT.C-1"]) == run
    assert bakeoff(call, {}, "bakeoff-void", ["L5-MAT.C-1", "broken run"]) == run
    for command, args in (("bakeoff-runs", []), ("bakeoff-read", []), ("bakeoff-void", ["x"])):
        with pytest.raises(SmokeFailed, match="needs"):
            bakeoff(call, {}, command, args)
    assert sent == [
        ("GET", "/v1/l5/bakeoff?scope_id=MAT.C", None),
        ("GET", "/v1/l5/bakeoff/L5-MAT.C-1", None),
        ("POST", "/v1/l5/bakeoff/L5-MAT.C-1/void", {"reason": "broken run"}),
    ]
    assert capsys.readouterr().out.count('"run_id": "L5-MAT.C-1"') == 3


def test_the_flags_command_lists_each_flag(capsys: pytest.CaptureFixture[str]) -> None:
    from kshitij.ops.smoke import flags

    item = {
        "item_id": "i1",
        "concept_id": "MAT.C",
        "flags": [{"code": "key_mismatch", "field": "probes[0]", "message": "stated B, solved C"}],
    }

    def call(method: str, path: str, body: Any, auth: dict[str, str]) -> Reply:
        assert (method, path) == ("GET", "/v1/review/items?kind=layer_l8&state=pending&limit=200")
        return Reply(200, {"items": [item], "next_cursor": None}, {})

    assert flags(call, {}, "layer_l8") == [item]
    out = capsys.readouterr().out
    assert "stated B, solved C" in out
    assert '"flags": 1' in out

    def refused(*_: Any) -> Reply:
        return Reply(403, {"code": "forbidden"}, {})

    with pytest.raises(SmokeFailed, match="403"):
        flags(refused, {}, "layer_l8")


def test_the_explain_command_prints_the_chain_and_its_cost(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from kshitij.ops.smoke import explain

    decision = {
        "kind": "option_match", "entity_type": "questions", "entity_id": "Q1",
        "outcome": "approved", "actor": "faculty-1", "prompt_version": "option_match/v1",
        "created_at": "2026-12-13T10:00:00Z",
    }  # fmt: skip
    body = {
        "entity_type": "questions", "entity_id": "Q1", "max_depth": 5, "truncated": False,
        "cost_usd": "0.0123", "decisions": [{"depth": 0, "decision": decision}],
        "entities": [{"entity_type": "questions", "entity_id": "Q1", "depth": 0, "calls": 2,
                      "cost_usd": "0.0123"}],
        "unreadable_refs": [],
    }  # fmt: skip

    def call(method: str, path: str, _: Any, auth: dict[str, str]) -> Reply:
        assert (method, path) == ("GET", "/v1/decisions/explain?entity=questions%3AQ1")
        return Reply(200, body, {})

    assert explain(call, {}, "questions:Q1") == body
    out = capsys.readouterr().out
    assert '"outcome": "approved"' in out
    assert '"calls": 2' in out
    assert '"cost_usd": "0.0123"' in out

    def refused(*_: Any) -> Reply:
        return Reply(403, {"code": "forbidden"}, {})

    with pytest.raises(SmokeFailed, match="403"):
        explain(refused, {}, "questions:Q1")


def test_read_prints_the_record_and_revise_stages_it(capsys: pytest.CaptureFixture[str]) -> None:
    from kshitij.ops.smoke import record

    seen: list[tuple[str, str]] = []

    def call(method: str, path: str, _: Any, auth: dict[str, str]) -> Reply:
        seen.append((method, path))
        if method == "GET":
            found = {"misconceptions": [{"remediation": "Check it."}]}
            at = "2026-12-11T04:34:32Z"
            body = {"state": "approved", "approved_by": "faculty-1", "approved_at": at}
            return Reply(200, {**body, "record": found}, {})
        return Reply(200, {"concepts": [{"concept_id": "MAT.X", "status": "staged",
                                         "item_id": "i-1", "cost_usd": "0"}]}, {})  # fmt: skip

    record(call, {}, "read", "L5", "MAT.X")
    record(call, {}, "revise", "L5", "MAT.X")
    out = capsys.readouterr().out
    assert seen == [("GET", "/v1/layers/L5/MAT.X"), ("POST", "/v1/layers/L5/MAT.X/revise")]
    assert '"remediation": "Check it."' in out
    assert '"item_id": "i-1"' in out

    def refused(*_: Any) -> Reply:
        return Reply(409, {"code": "pending"}, {})

    with pytest.raises(SmokeFailed, match="409"):
        record(refused, {}, "revise", "L5", "MAT.X")


def test_the_web_check_wants_sign_in_and_a_working_proxy() -> None:
    answers = {"/api/health": 200, "/sign-in": 200, "/api/v1/me": 401}

    def call(method: str, path: str, body: dict[str, Any] | None, headers: dict[str, str]) -> Reply:
        return Reply(answers[path], "", {})

    web(call)
    answers["/api/v1/me"] = 502  # the app is up but cannot reach the API
    with pytest.raises(SmokeFailed, match="/api/v1/me"):
        web(call)
