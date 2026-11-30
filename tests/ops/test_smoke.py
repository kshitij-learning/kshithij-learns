"""The smoke test and the B09 exit demo (B09), driven against the real app in-process with
its local queue, a migrated database seeded by `demo_seed`, and a dev-signed token."""

from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from kshitij.db import demo_seed, migrate
from kshitij.main import create_app
from kshitij.ops.smoke import Reply, SmokeFailed, demo, smoke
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
            smoke(adapter(client), auth)
        with pytest.raises(SmokeFailed, match="expected 200, got 401"):
            smoke(adapter(client), {})


def test_the_demo_reports_a_run_that_does_not_succeed() -> None:
    replies = iter(
        [
            Reply(200, {"status": "ready"}, {}),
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
