"""Deploy-time roles (B09): the services' login user can read and write rows but not change
the schema or rewrite the audit trail; app role grants are idempotent."""

import uuid
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

from kshitij.db import migrate, roles

PASSWORD = "a-test-only-password-0123"  # noqa: S105 - throwaway role in a test container


def as_login(url: str, name: str) -> str:
    parts = urlsplit(url)
    host = parts.netloc.rsplit("@", 1)[1]
    return urlunsplit(parts._replace(netloc=f"{name}:{PASSWORD}@{host}"))


def test_the_service_login_writes_rows_but_cannot_change_the_schema(
    database_url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    migrate.main(["upgrade", "head"])
    name = f"svc_{uuid.uuid4().hex[:8]}"
    monkeypatch.setenv("DB_LOGIN_PASSWORD", PASSWORD)
    assert roles.main(["login", name, "--member-of", "studio_api_role"]) == 0
    assert roles.main(["login", name, "--member-of", "studio_api_role"]) == 0  # re-password

    with psycopg.connect(as_login(database_url, name), autocommit=True) as conn:
        conn.execute("INSERT INTO user_roles (auth_uid, role, granted_by) VALUES ('u', 'ops', 't')")
        conn.execute(
            "INSERT INTO pipeline_runs (pipeline, subject, state, started_by) "
            "VALUES ('dummy', 'Mathematics', 'running', 'u')"
        )
        assert conn.execute("SELECT count(*) FROM pipeline_runs").fetchone() == (1,)
        for statement in (
            "ALTER TABLE review_actions DISABLE TRIGGER review_actions_no_update_or_delete",
            "DROP TABLE decision_log",
            "CREATE TABLE sneaky (id int)",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(statement)
    assert f"login {name} is a member of studio_api_role" in capsys.readouterr().out


def test_login_refuses_unknown_groups_and_short_passwords(
    database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    migrate.main(["upgrade", "head"])
    with (
        psycopg.connect(database_url, autocommit=True) as conn,
        pytest.raises(ValueError, match="is not one of"),
    ):
        roles.login(conn, "x", "cloudsqlsuperuser", PASSWORD)
    monkeypatch.setenv("DB_LOGIN_PASSWORD", "short")
    with pytest.raises(SystemExit):
        roles.main(["login", "x", "--member-of", "studio_api_role"])


def test_grant_is_idempotent_and_audited(
    database_url: str, capsys: pytest.CaptureFixture[str]
) -> None:
    migrate.main(["upgrade", "head"])
    sa = "tasks@p.iam.gserviceaccount.com"

    roles.main(["grant", sa, "worker", "--by", "deploy"])
    roles.main(["grant", sa, "worker", "--by", "deploy"])

    assert capsys.readouterr().out.splitlines() == [
        f"granted: worker to {sa}",
        f"already held: worker to {sa}",
    ]
    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT role, granted_by FROM user_roles").fetchall() == [
            ("worker", "deploy")
        ]
