"""Reading NTA's published key PDF (B13, D7): the real JEE Main 2026 Session 2 final key's
text layer (four of its pages, committed as a fixture) read on its own, then imported over
HTTP onto the 4 April Shift 2 and 5 April Shift 1 papers on a real database."""

from typing import Any

from fastapi.testclient import TestClient

from kshitij.papers.keys import DROP
from kshitij.papers.nta_key import KeyLine, read_key, unusual
from tests.papers.pdfgen import fixture_pages
from tests.papers.test_papers_api import api, as_user, fake_pdf, rows, upload
from tests.papers.test_transcription_api import act, ready, run

__all__ = ["api"]
KEY = "NTA_KEY_APR26_S2"  # 4 Apr First and Second, 5 Apr First, 6 Apr Second (in India)


def test_every_pair_of_the_real_key_is_read_whatever_its_answer_looks_like() -> None:
    lines = read_key(fixture_pages(KEY))
    by_id = {x.nta_question_id: x for x in lines}

    assert len(lines) == len(by_id) == 4 * 75
    assert by_id["695278376"].answer == "6952781276"  # 4 Apr Shift 2, Q1: an option id
    assert by_id["695278261"] == KeyLine("695278261", DROP, "Dropped")
    assert by_id["695278372"] == KeyLine("695278372", "41,42", "41 or 42")
    assert by_id["695278325"] == KeyLine("695278325", DROP, "Any non -negative Integer")
    assert by_id["6911211245"].answer == "6911214242,6911214244"  # two options accepted
    assert by_id["695278322"].answer == "126"
    assert [x.nta_question_id for x in unusual(lines)] == ["695278372", "695278325", "6911211245"]


def valid(client: TestClient, name: str) -> None:
    ops = as_user(client, "ops-1")
    assert upload(client, "ops-1", fake_pdf(name), filename=f"{name}.pdf").status_code == 201
    client.post(f"/v1/papers/{name}/parse", headers=ops)
    assert client.post(f"/v1/papers/{name}/validate", headers=ops).status_code == 200


def number_of(client: TestClient, paper_id: str, qid: str) -> int:
    found = client.get(f"/v1/papers/{paper_id}", headers=as_user(client, "ops-1")).json()
    return next(int(q["number"]) for q in found["layout"] if q["source_question_id"] == qid)


def import_key(client: TestClient, uri: str, uid: str = "ops-1") -> Any:
    return client.post("/v1/answer-keys/import", json={"uri": uri}, headers=as_user(client, uid))


def test_the_published_key_is_split_by_paper_stored_joined_and_reported(
    api: TestClient, database_url: str
) -> None:
    root = api.app.state.intake.store.root  # type: ignore[attr-defined]
    (root / "incoming").mkdir(parents=True, exist_ok=True)
    key = root / "incoming" / "20260420409057044.pdf"
    key.write_bytes(fake_pdf(KEY))
    with api:
        ready(api)  # 4 April Shift 2
        valid(api, "JEE_APR26_5S1")
        physics = run(api, subjects=["Physics"]).json()["subjects"][0]
        act(api, physics["item_id"], "approve")
        first = import_key(api, key.as_uri())
        again = import_key(api, key.as_uri())
        faculty = import_key(api, key.as_uri(), "faculty-1")
        missing = import_key(api, (root / "incoming" / "none.pdf").as_uri())
        any_integer = number_of(api, "JEE_APR26_5S1", "695278325")
        either = number_of(api, "JEE_APR26_5S1", "695278372")

    assert first.status_code == 200, first.text
    out = first.json()
    assert out["source"] == "NTA key 20260420409057044.pdf"
    assert (out["lines"], out["unmatched"]) == (300, 150)  # 4 Apr First, 6 Apr Second: not here
    papers = {p["paper_id"]: p for p in out["papers"]}
    assert sorted(papers) == ["JEE_APR26_4S2", "JEE_APR26_5S1"]
    s2 = papers["JEE_APR26_4S2"]["report"]
    assert (papers["JEE_APR26_4S2"]["status"], s2["version"]) == ("stored", 1)
    assert (len(s2["matched"]), s2["missing"], s2["invalid"], s2["dropped"]) == (75, [], [], [])
    assert s2["joined"] == 25  # Physics, approved; the rest wait for faculty
    assert len(s2["awaiting"]) == 50
    s1 = papers["JEE_APR26_5S1"]["report"]
    assert (len(s1["matched"]), s1["dropped"], s1["invalid"]) == (74, [any_integer], [])
    assert either in s1["matched"]
    assert [x["printed"] for x in out["unusual"]] == [
        "41 or 42",
        "Any non -negative Integer",
        "6911214242, 6911214244",
    ]
    # run again: nothing stored twice
    assert [p["status"] for p in again.json()["papers"]] == ["already_stored"] * 2
    assert rows(database_url, "SELECT count(*) FROM answer_keys") == [(2,)]
    assert faculty.status_code == 403
    assert (missing.status_code, missing.json()["code"]) == (404, "not_found")
    assert rows(
        database_url,
        "SELECT answer_status, count(*) FROM questions GROUP BY 1",
    ) == [("nta_key", 25)]


def send_key(client: TestClient, body: bytes, uid: str = "ops-1", name: str = "key.pdf") -> Any:
    return client.post(
        "/v1/answer-keys",
        params={"filename": name},
        content=body,
        headers={**as_user(client, uid), "Content-Type": "application/pdf"},
    )


def test_the_key_pdf_sent_from_the_studio_is_stored_once_and_imported(api: TestClient) -> None:
    root = api.app.state.intake.store.root  # type: ignore[attr-defined]
    with api:
        ready(api)  # 4 April Shift 2
        first = send_key(api, fake_pdf(KEY), name="20260420409057044.pdf")
        again = send_key(api, fake_pdf(KEY), name="20260420409057044.pdf")
        faculty = send_key(api, fake_pdf(KEY), "faculty-1")
        not_pdf = send_key(api, b"hello")
        empty = send_key(api, b"")
        no_pairs = send_key(api, fake_pdf("JEE_APR26_4S2"))  # a paper, not a key

    assert first.status_code == 200, first.text
    out = first.json()
    assert out["source"] == "NTA key 20260420409057044.pdf"
    assert [(p["paper_id"], p["status"]) for p in out["papers"]] == [("JEE_APR26_4S2", "stored")]
    assert (out["lines"], out["unmatched"]) == (300, 225)
    assert [p["status"] for p in again.json()["papers"]] == ["already_stored"]
    assert len(list((root / "keys").glob("*.pdf"))) == 1  # stored under its hash, once
    assert faculty.status_code == 403
    assert (not_pdf.status_code, not_pdf.json()["code"]) == (415, "not_pdf")
    assert (empty.status_code, empty.json()["code"]) == (422, "empty_upload")
    assert (no_pairs.status_code, no_pairs.json()["code"]) == (422, "not_a_key")
