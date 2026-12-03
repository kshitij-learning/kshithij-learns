"""Paper intake over HTTP on a real database (B11): the exit (five papers upload, parse and
validate), the duplicate file and the duplicate shift refused, the 2023 layout refused, an
invalid paper named and fixed by a re-parse, roles, media checks, Idempotency-Key, and the
rows it leaves.

The committed text layers stand in for `pdftotext` here, so these run without poppler; the
last test runs the real `pdftotext` on a PDF written from a text layer.
"""

import hashlib
import shutil
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from kshitij.db import migrate
from kshitij.main import create_app
from kshitij.papers import api as papers_api
from kshitij.papers import layout
from tests.kernel.conftest import make_settings
from tests.papers.pdfgen import fixture_pages, pdf
from tools import dev_token

ROLES = {"ops-1": "ops", "admin-1": "admin", "faculty-1": "faculty"}
APRIL_2026 = ["JEE_APR26_4S2", "JEE_APR26_5S1", "JEE_APR26_5S2", "JEE_APR26_6S1", "JEE_APR26_6S2"]
MARK = b"%PDF-1.4\n% fixture "


def fake_pdf(name: str, extra: bytes = b"") -> bytes:
    """A stand-in PDF: its bytes name the committed text layer `extract_fixture` returns."""
    return MARK + name.encode() + b"\n" + extra


def extract_fixture(data: bytes) -> list[str]:
    if not data.startswith(MARK):
        return layout.extract(data)
    name, _, _ = data.removeprefix(MARK).partition(b"\n")
    return fixture_pages(name.decode())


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
    app = create_app(
        make_settings(tmp_path, database_url=database_url, papers_dir=str(tmp_path / "store"))
    )
    app.state.intake.extract = extract_fixture
    client = TestClient(app)
    client.headers["X-Keys"] = str(tmp_path)
    return client


def as_user(client: TestClient, uid: str) -> dict[str, str]:
    minted = dev_token.mint(Path(client.headers["X-Keys"]), uid, "test-project")
    return {"Authorization": f"Bearer {minted}"}


def upload(
    client: TestClient, uid: str, body: bytes, filename: str = "paper.pdf", **headers: str
) -> Any:
    return client.post(
        "/v1/papers",
        params={"filename": filename},
        content=body,
        headers={**as_user(client, uid), "Content-Type": "application/pdf", **headers},
    )


def rows(url: str, sql: str, *args: Any) -> list[tuple[Any, ...]]:
    with psycopg.connect(url) as conn:
        return conn.execute(sql, args).fetchall()


def test_the_exit_five_papers_upload_parse_and_validate(
    api: TestClient, database_url: str, tmp_path: Path
) -> None:
    with api:
        ops = as_user(api, "ops-1")
        uploaded = [upload(api, "ops-1", fake_pdf(n), f"{n}.pdf") for n in APRIL_2026]
        parsed = [api.post(f"/v1/papers/{n}/parse", headers=ops) for n in APRIL_2026]
        validated = [api.post(f"/v1/papers/{n}/validate", headers=ops) for n in APRIL_2026]
        listed = api.get("/v1/papers", headers=as_user(api, "faculty-1")).json()
        detail = api.get("/v1/papers/JEE_APR26_4S2", headers=as_user(api, "faculty-1")).json()

    assert [r.status_code for r in uploaded] == [201] * 5, uploaded[0].text
    first = uploaded[0].json()
    assert {k: first[k] for k in ("paper_id", "session", "state", "pages", "questions")} == {
        "paper_id": "JEE_APR26_4S2",
        "session": "2026-04-04 Shift 2",
        "state": "uploaded",
        "pages": 30,
        "questions": 0,
    }
    assert first["sha256"] == hashlib.sha256(fake_pdf("JEE_APR26_4S2")).hexdigest()
    assert first["uploaded_by"] == "ops-1"
    assert [r.json()["paper"]["state"] for r in parsed] == ["parsed"] * 5
    assert [(r.json()["paper"]["state"], r.json()["paper"]["issues"]) for r in validated] == [
        ("valid", [])
    ] * 5

    assert [p["paper_id"] for p in listed["papers"]] == APRIL_2026
    assert {p["questions"] for p in listed["papers"]} == {75}
    assert listed["papers"][0]["by_subject"] == [
        {"subject": s, "mcq": 20, "numeric": 5} for s in ("Mathematics", "Physics", "Chemistry")
    ]
    assert listed["next_cursor"] is None
    assert len(detail["layout"]) == 75
    assert detail["layout"][0] == {
        "position": 1,
        "number": 1,
        "source_question_id": "695278376",
        "question_type": "MCQ",
        "subject": "Mathematics",
        "section": "Section A",
        "page": 1,
        "option_ids": ["6952781276", "6952781277", "6952781278", "6952781279"],
    }
    assert detail["layout"][20]["question_type"] == "SA"
    assert detail["layout"][20]["option_ids"] == []

    assert rows(database_url, "SELECT count(*) FROM paper_questions") == [(375,)]
    assert rows(database_url, "SELECT count(*) FROM paper_question_options") == [(1200,)]
    assert rows(
        database_url, "SELECT DISTINCT source_format, exam_type, year, state FROM papers"
    ) == [("nta_text", "jee_mains", 2026, "valid")]
    stored = sorted(p.name for p in (tmp_path / "store" / "papers").iterdir())
    assert stored == sorted(f"{hashlib.sha256(fake_pdf(n)).hexdigest()}.pdf" for n in APRIL_2026)


def test_a_duplicate_file_and_a_duplicate_shift_are_refused(
    api: TestClient, database_url: str
) -> None:
    with api:
        assert upload(api, "ops-1", fake_pdf("JEE_APR26_5S1")).status_code == 201
        same_file = upload(api, "admin-1", fake_pdf("JEE_APR26_5S1"), "renamed.pdf")
        same_shift = upload(api, "ops-1", fake_pdf("JEE_APR26_5S1", b"re-scanned"))

    assert same_file.status_code == 409
    assert same_file.json()["code"] == "duplicate_file"
    assert "already uploaded as JEE_APR26_5S1" in same_file.json()["detail"]
    assert same_shift.status_code == 409
    assert same_shift.json()["code"] == "duplicate_session"
    assert "2026-04-05 Shift 1 was already uploaded" in same_shift.json()["detail"]
    assert rows(database_url, "SELECT count(*) FROM papers") == [(1,)]


def test_the_2023_layout_is_refused_and_nothing_is_kept(
    api: TestClient, database_url: str, tmp_path: Path
) -> None:
    with api:
        refused = upload(api, "ops-1", fake_pdf("JEE_2023_SET141"), "paper1-2023.pdf")

    assert refused.status_code == 422
    assert refused.json()["code"] == "unsupported_layout"
    assert "'141'" in refused.json()["detail"]
    assert rows(database_url, "SELECT count(*) FROM papers") == [(0,)]
    assert not (tmp_path / "store").exists()


def test_an_invalid_paper_names_its_problem_and_a_reparse_resets_it(
    api: TestClient, database_url: str
) -> None:
    with api:
        ops = as_user(api, "ops-1")
        assert upload(api, "ops-1", fake_pdf("JEE_APR26_6S1")).status_code == 201
        early = api.post("/v1/papers/JEE_APR26_6S1/validate", headers=ops)
        # Break question 1's third option id in the stored layout and validate.
        api.post("/v1/papers/JEE_APR26_6S1/parse", headers=ops)
        third = rows(
            database_url,
            "SELECT source_option_id FROM paper_question_options "
            "WHERE paper_id = 'JEE_APR26_6S1' AND position = 1 AND option_index = 3",
        )[0][0]
        with psycopg.connect(database_url, autocommit=True) as conn:
            conn.execute(
                "DELETE FROM paper_question_options "
                "WHERE paper_id = 'JEE_APR26_6S1' AND position = 1 AND option_index = 3"
            )
        invalid = api.post("/v1/papers/JEE_APR26_6S1/validate", headers=ops).json()["paper"]
        reparsed = api.post("/v1/papers/JEE_APR26_6S1/parse", headers=ops).json()
        again = api.post("/v1/papers/JEE_APR26_6S1/validate", headers=ops).json()["paper"]

    assert early.status_code == 409
    assert early.json()["code"] == "not_parsed"
    assert third
    assert invalid["state"] == "invalid"
    assert [i["code"] for i in invalid["issues"]] == ["options"]
    assert invalid["issues"][0]["message"].startswith("question 1 (id ")
    assert reparsed["paper"]["state"] == "parsed"
    assert reparsed["paper"]["issues"] == []
    assert len(reparsed["layout"]) == 75  # replaced, not appended
    assert (again["state"], again["issues"]) == ("valid", [])
    assert rows(database_url, "SELECT count(*) FROM paper_questions") == [(75,)]


def test_roles_and_refusals(api: TestClient) -> None:
    with api:
        faculty_upload = upload(api, "faculty-1", fake_pdf("JEE_APR26_4S2"))
        no_token = api.post(
            "/v1/papers",
            params={"filename": "a.pdf"},
            content=fake_pdf("JEE_APR26_4S2"),
            headers={"Content-Type": "application/pdf"},
        )
        assert upload(api, "admin-1", fake_pdf("JEE_APR26_4S2")).status_code == 201
        faculty = as_user(api, "faculty-1")
        faculty_parse = api.post("/v1/papers/JEE_APR26_4S2/parse", headers=faculty)
        faculty_read = api.get("/v1/papers/JEE_APR26_4S2", headers=faculty)
        missing = api.get("/v1/papers/JEE_NOPE", headers=faculty)
        missing_parse = api.post("/v1/papers/JEE_NOPE/parse", headers=as_user(api, "ops-1"))
        no_name = api.post(
            "/v1/papers",
            content=fake_pdf("JEE_APR26_5S1"),
            headers={**as_user(api, "ops-1"), "Content-Type": "application/pdf"},
        )
        path_name = upload(api, "ops-1", fake_pdf("JEE_APR26_5S1"), "../etc/passwd")

    assert faculty_upload.status_code == 403
    assert no_token.status_code == 401
    assert faculty_parse.status_code == 403
    assert faculty_read.status_code == 200
    assert (missing.status_code, missing.json()["code"]) == (404, "not_found")
    assert missing_parse.status_code == 404
    assert no_name.status_code == 422
    assert path_name.status_code == 422


def test_media_checks(api: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(papers_api, "MAX_BYTES", 64)
    with api:
        ops = as_user(api, "ops-1")
        wrong_type = api.post(
            "/v1/papers",
            params={"filename": "a.pdf"},
            content=fake_pdf("JEE_APR26_4S2"),
            headers={**ops, "Content-Type": "application/octet-stream"},
        )
        not_pdf = upload(api, "ops-1", b"PK\x03\x04 a zip file")
        empty = upload(api, "ops-1", b"")
        too_big = upload(api, "ops-1", fake_pdf("JEE_APR26_4S2", b"x" * 100))

    assert (wrong_type.status_code, wrong_type.json()["code"]) == (415, "unsupported_media_type")
    assert (not_pdf.status_code, not_pdf.json()["code"]) == (415, "not_pdf")
    assert (empty.status_code, empty.json()["code"]) == (422, "empty_upload")
    assert (too_big.status_code, too_big.json()["code"]) == (413, "too_large")


def test_idempotency_key_replays_the_first_upload(api: TestClient, database_url: str) -> None:
    with api:
        first = upload(api, "ops-1", fake_pdf("JEE_APR26_5S2"), **{"Idempotency-Key": "k1"})
        replay = upload(api, "ops-1", fake_pdf("JEE_APR26_5S2"), **{"Idempotency-Key": "k1"})
        other = upload(api, "ops-1", fake_pdf("JEE_APR26_6S2"), **{"Idempotency-Key": "k1"})

    assert (first.status_code, replay.status_code) == (201, 201)
    assert replay.json() == first.json()
    assert (other.status_code, other.json()["code"]) == (409, "idempotency_conflict")
    assert rows(database_url, "SELECT count(*) FROM papers") == [(1,)]


def test_the_student_runtime_cannot_read_papers(api: TestClient, database_url: str) -> None:
    privileges = rows(
        database_url,
        "SELECT t, has_table_privilege('student_api_role', t, 'SELECT'), "
        "has_table_privilege('studio_api_role', t, 'INSERT') FROM unnest(%s::text[]) AS t",
        ["papers", "paper_questions", "paper_question_options"],
    )
    assert privileges == [
        ("papers", False, True),
        ("paper_questions", False, True),
        ("paper_question_options", False, True),
    ]


@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="pdftotext is not installed")
def test_a_real_pdf_through_pdftotext(api: TestClient) -> None:
    with api:
        ops = as_user(api, "ops-1")
        out = upload(api, "ops-1", pdf(fixture_pages("JEE_APR26_6S2")), "6S2.pdf")
        api.post("/v1/papers/JEE_APR26_6S2/parse", headers=ops)
        valid = api.post("/v1/papers/JEE_APR26_6S2/validate", headers=ops).json()["paper"]

    assert out.status_code == 201, out.text
    assert (valid["state"], valid["questions"], valid["issues"]) == ("valid", 75, [])
