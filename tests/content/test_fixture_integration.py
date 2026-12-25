"""The fixture in a real database (B29): it loads once into the shared tables, marked fixture;
the flags cannot be faked; published cards cannot change; unload removes everything,
including dev answers; prod refuses it at load and at readiness."""

from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from kshitij.content import fixture
from kshitij.db import migrate
from kshitij.main import create_app
from tests.kernel.conftest import make_settings

VERSION = "fixture-functions-domain-v2"


@pytest.fixture
def db(database_url: str) -> str:
    migrate.main(["upgrade", "head"])
    return database_url


def rows(url: str, sql: str, *args: object) -> list[tuple[Any, ...]]:
    with psycopg.connect(url) as conn:
        return conn.execute(sql, args).fetchall()


def test_the_fixture_loads_once_into_the_shared_tables(db: str) -> None:
    with psycopg.connect(db, autocommit=True) as conn:
        first = fixture.load(conn, fixture.read_spec(), "admin-1")
        again = fixture.load(conn, fixture.read_spec(), "admin-1")

    assert (first, again) == (26, 0)
    assert rows(db, "SELECT state, fixture, published_by FROM content_versions") == [
        ("published", True, "admin-1")
    ]
    counts = rows(
        db,
        "SELECT (SELECT count(*) FROM concept_nodes WHERE fixture), "
        "(SELECT count(*) FROM misconceptions WHERE fixture), "
        "(SELECT count(*) FROM questions WHERE fixture), "
        "(SELECT count(*) FROM question_options WHERE fixture), "
        "(SELECT count(*) FROM diagnostic_probes WHERE fixture AND correct_label IS NOT NULL), "
        "(SELECT count(*) FROM diagnostic_cards)",
    )
    assert counts == [(5, 4, 10, 32, 4, 26)]
    # Visible because they are fixture, never because a faculty member approved them.
    assert rows(
        db,
        "SELECT count(*) FROM misconceptions WHERE faculty_approved "
        "UNION ALL SELECT count(*) FROM diagnostic_probes WHERE faculty_approved",
    ) == [(0,), (0,)]
    by_type = rows(db, "SELECT card_type, count(*) FROM diagnostic_cards GROUP BY 1 ORDER BY 1")
    assert by_type == [("concept_fallback", 7), ("execution_slip", 9), ("misconception", 10)]
    # The card row agrees with its option, and its probe carries the key.
    card = rows(
        db,
        "SELECT c.card, o.option_label, p.correct_label FROM diagnostic_cards c "
        "JOIN question_options o USING (option_id) JOIN diagnostic_probes p USING (probe_id) "
        "WHERE c.question_id = 'FIX_Q01' AND c.misconception_id = 'FIX.MIS.FUNC_DOMAIN.01'",
    )[0]
    assert card[1] == "A"  # v2 moved this misconception from B to A
    assert card[0]["probe"]["correct_label"] == card[2] == "C"
    numeric = rows(
        db, "SELECT option_id, card->>'reason' FROM diagnostic_cards WHERE question_id = 'FIX_Q09'"
    )
    assert numeric == [(None, "numeric")]


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO concept_nodes (concept_id, subject, level, name, fixture) "
        "VALUES ('MAT.REAL', 'Mathematics', 5, 'x', true)",
        "INSERT INTO concept_nodes (concept_id, subject, level, name) "
        "VALUES ('FIX.SNEAKY', 'Mathematics', 5, 'x')",
        "INSERT INTO questions (question_id, exam_type, subject, question_text, question_type, "
        "correct_answer, order_in_paper) VALUES ('FIX_Q99', 'JEE Main', 'Mathematics', 'x', "
        "'MCQ', 'A', 1)",
        "INSERT INTO question_options (question_id, option_label, option_text, is_correct) "
        "VALUES ('FIX_Q01', 'E', 'x', false)",
        "INSERT INTO content_versions (version_id, label, fixture, created_by) "
        "VALUES ('real-v1', 'x', true, 't')",
    ],
    ids=[
        "flag without prefix",
        "prefix without flag",
        "fixture question unflagged",
        "option unlike its question",
        "fixture version misnamed",
    ],
)
def test_the_fixture_flag_cannot_be_faked(db: str, statement: str) -> None:
    with psycopg.connect(db, autocommit=True) as conn:
        fixture.load(conn, fixture.read_spec(), "t")
        with pytest.raises((psycopg.errors.CheckViolation, psycopg.errors.RaiseException)):
            conn.execute(statement)


def test_published_cards_and_versions_cannot_change(db: str) -> None:
    with psycopg.connect(db, autocommit=True) as conn:
        fixture.load(conn, fixture.read_spec(), "t")
        conn.execute(
            "INSERT INTO content_versions (version_id, label, fixture, created_by, state, "
            "published_by, published_at) VALUES ('real-v1', 'real', false, 't', 'published', "
            "'t', now())"
        )
        for statement in (
            "UPDATE diagnostic_cards SET card_type = card_type",
            "INSERT INTO diagnostic_cards (content_version, question_id, option_id, card_type, "
            "concept_id, card) SELECT content_version, question_id, NULL, 'concept_fallback', "
            "concept_id, card FROM diagnostic_cards WHERE question_id = 'FIX_Q10'",
            "UPDATE content_versions SET state = 'draft' WHERE fixture",
        ):
            with pytest.raises(psycopg.errors.RaiseException):
                conn.execute(statement)
        conn.execute("UPDATE content_versions SET state = 'retired' WHERE fixture")
        with pytest.raises(psycopg.errors.RaiseException, match="retired"):
            conn.execute("UPDATE content_versions SET state = 'published' WHERE fixture")


def test_unload_removes_the_fixture_and_answers_that_point_at_it(db: str) -> None:
    with psycopg.connect(db, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO concept_nodes (concept_id, subject, level, name) "
            "VALUES ('MAT.REAL', 'Mathematics', 5, 'Real concept')"
        )
        fixture.load(conn, fixture.read_spec(), "t")
        conn.execute(
            "INSERT INTO students (student_id, name, auth_uid) VALUES "
            "('00000000-0000-4000-8000-000000000001', 'Demo', 'demo-1')"
        )
        conn.execute(
            "INSERT INTO student_answers (student_id, question_id, chosen_option_id, is_correct) "
            "SELECT '00000000-0000-4000-8000-000000000001', question_id, option_id, false "
            "FROM question_options WHERE question_id = 'FIX_Q01' AND option_label = 'B'"
        )
        conn.execute(
            "INSERT INTO student_gap_profiles (student_id, concept_id) "
            "VALUES ('00000000-0000-4000-8000-000000000001', 'FIX.MAT.FUNC.DOMAIN')"
        )
        removed = fixture.unload(conn)
        reloaded = fixture.load(conn, fixture.read_spec(), "t")

    assert removed["student_answers"] == removed["student_gap_profiles"] == 1
    assert (removed["diagnostic_cards"], removed["concept_nodes"]) == (26, 5)
    assert rows(db, "SELECT concept_id FROM concept_nodes WHERE NOT fixture") == [("MAT.REAL",)]
    assert reloaded == 26  # a clean unload can be loaded again


def test_the_command_refuses_outside_dev_and_staging(
    db: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for environment in ("prod", ""):
        monkeypatch.setenv("DEPLOY_ENVIRONMENT", environment)
        assert fixture.main(["load"]) == 2
    monkeypatch.setenv("DEPLOY_ENVIRONMENT", "staging")
    assert fixture.main(["load", "--by", "deploy"]) == 0
    assert fixture.main(["load"]) == 0
    assert fixture.main(["unload"]) == 0
    assert fixture.main(["check"]) == fixture.main(["sheet"]) == 0
    out = capsys.readouterr().out
    assert "refused: fixture content is loaded only in dev and staging, not prod" in out
    assert "26 cards loaded and published" in out
    assert "already loaded" in out
    assert '"diagnostic_cards": 26' in out
    assert rows(db, "SELECT count(*) FROM content_versions") == [(0,)]


@pytest.mark.parametrize(
    ("environment", "version", "status", "detail"),
    [
        ("dev", VERSION, 200, None),
        ("staging", VERSION, 200, None),
        ("prod", VERSION, 503, "prod refuses fixture content"),
        ("dev", "missing-v9", 503, "does not exist"),
        ("dev", "draft-v1", 503, "is draft, not published"),
    ],
)
def test_readiness_refuses_unservable_content(
    db: str, tmp_path: Path, environment: str, version: str, status: int, detail: str | None
) -> None:
    from tools import dev_token

    with psycopg.connect(db, autocommit=True) as conn:
        fixture.load(conn, fixture.read_spec(), "t")
        conn.execute(
            "INSERT INTO content_versions (version_id, label, fixture, created_by) "
            "VALUES ('draft-v1', 'draft', false, 't')"
        )
    dev_token.init(tmp_path)
    overrides: dict[str, object] = {
        "database_url": db,
        "environment": environment,
        "content_version": version,
    }
    if environment != "dev":  # shared environments trust only Google and real providers
        overrides.update(
            auth_jwks_file=None,
            llm_provider="vertex",
            queue_provider="cloud_tasks",
            worker_url="https://w.example",
            tasks_service_account="t@p.iam.gserviceaccount.com",
            papers_bucket="kshitij-test-papers",
        )
    app = create_app(
        make_settings(tmp_path, **overrides),
    )
    with TestClient(app) as client:
        response = client.get("/readyz")

    assert response.status_code == status
    if detail:
        assert detail in response.json()["detail"]
    else:
        assert response.json()["content_versions"] == [version]


def test_the_key_sheet_reads_back_what_the_fixture_file_says(db: str) -> None:
    """B25: the e2e tests read keys from this sheet once the fixture is gone, so for the
    fixture it must agree with the fixture file option for option."""
    import asyncio

    from psycopg import AsyncConnection

    from kshitij.content import keysheet

    with psycopg.connect(db, autocommit=True) as conn:
        fixture.load(conn, fixture.read_spec(), "admin-1")

    async def read() -> dict[str, Any]:
        async with await AsyncConnection.connect(db) as conn:
            return await keysheet.sheet(conn, VERSION)

    found = asyncio.run(read())
    spec = fixture.read_spec()
    assert found["version"] == VERSION
    assert [q["question_id"] for q in found["questions"]] == sorted(
        q.question_id for q in spec.questions
    )
    by_id = {q["question_id"]: q for q in found["questions"]}
    for q in spec.questions:
        got = by_id[q.question_id]
        assert (got["type"], got["concept_id"]) == (q.type, q.concept_id)
        assert got["correct_answer"] == q.correct_answer
        for option in q.options:
            mine = next(o for o in got["options"] if o["label"] == option.label)
            assert mine["is_correct"] == (option.label == q.correct_answer)
            if option.diagnosis is not None:
                assert mine["diagnosis"]["type"] == option.diagnosis.type
    q01 = next(o for o in by_id["FIX_Q01"]["options"] if o["label"] == "A")
    assert q01["diagnosis"] == {
        "type": "misconception",
        "misconception_id": "FIX.MIS.FUNC_DOMAIN.01",
    }
    assert by_id["FIX_Q01"]["concept_name"] != by_id["FIX_Q01"]["concept_id"]
    assert {(q["chapter_id"], q["chapter_name"]) for q in found["questions"]} == {
        ("FIX.MAT.FUNC", "Functions")
    }
    # each card's id, so a presenter can run explain on it (v0.48)
    ids = {r[0] for r in rows(db, "SELECT card_id::text FROM diagnostic_cards "
                              "WHERE content_version = %s", VERSION)}  # fmt: skip
    listed = [o["card_id"] for q in found["questions"] for o in q["options"] if "card_id" in o]
    listed += [q["card_id"] for q in found["questions"] if "card_id" in q]
    assert sorted(listed) == sorted(ids)
    assert all("card_id" in o for q in found["questions"] for o in q["options"]
               if "diagnosis" in o)  # fmt: skip
