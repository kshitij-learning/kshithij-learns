"""Transcription over HTTP on a real database (B12), with the fake model and stand-ins for
poppler: a valid paper becomes three `paper_subject` review items with flags and pages; a
re-run skips them; a failing chunk shrinks to sections and halves, and what still fails goes
to faculty flagged, never guessed; approval writes the served tables as `approved`, which
students cannot see; edits are checked; roles and states are enforced."""

import json
import re
import struct
import threading
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from kshitij.llm.fake import json_response, transcribe
from kshitij.llm.types import ProviderRequest, ProviderResponse
from kshitij.papers import pdf
from kshitij.resilience.breaker import BreakerPolicy
from kshitij.resilience.errors import TimedOut
from kshitij.resilience.retry import RetryPolicy
from tests.papers.pdfgen import fixture_pages
from tests.papers.test_papers_api import MARK, api, as_user, fake_pdf, rows, upload

__all__ = ["api"]  # the fixture, reused from the intake tests
PAPER = "JEE_APR26_4S2"
WIDTH, HEIGHT = 827, 1170


def png(width: int, height: int) -> bytes:
    return b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + struct.pack(">II", width, height) + b"fake"


class Tools:
    """Poppler's stand-in: a cut names its pages; pages and crops are PNG headers."""

    def __init__(self) -> None:
        self.cuts: list[tuple[int, int]] = []
        self.crops: list[tuple[int, list[int]]] = []

    def cut(self, data: bytes, first: int, last: int) -> bytes:
        self.cuts.append((first, last))  # like poppler, every cut gets a fresh /ID
        return b"%PDF cut " + f"{first}-{last} /ID {len(self.cuts)}".encode()

    def render(self, data: bytes, dpi: int = pdf.PAGE_DPI) -> list[pdf.Page]:
        name = data.removeprefix(MARK).split(b"\n", 1)[0].decode()
        count = len(fixture_pages(name))
        return [pdf.Page(n, png(WIDTH, HEIGHT), WIDTH, HEIGHT) for n in range(1, count + 1)]

    def crop(self, data: bytes, page: int, box: list[int], width: int, height: int) -> bytes:
        pdf.window(box, width, height)  # a bad box is refused as poppler's crop would be
        self.crops.append((page, box))
        return png(100, 50)


def ready(client: TestClient, tools: Tools | None = None) -> Tools:
    """Upload, parse and validate the 4 April Shift 2 paper; poppler is stood in for."""
    ops = as_user(client, "ops-1")
    assert upload(client, "ops-1", fake_pdf(PAPER)).status_code == 201
    client.post(f"/v1/papers/{PAPER}/parse", headers=ops)
    assert (
        client.post(f"/v1/papers/{PAPER}/validate", headers=ops).json()["paper"]["state"] == "valid"
    )
    found = tools or Tools()
    client.app.state.transcriber.tools = found  # type: ignore[attr-defined]
    return found


def script(client: TestClient, fn: Any) -> list[ProviderRequest]:
    provider = client.app.state.gateway.provider  # type: ignore[attr-defined]
    provider.script = fn
    return provider.requests  # type: ignore[no-any-return]


def run(client: TestClient, uid: str = "ops-1", **body: Any) -> Any:
    return client.post(
        f"/v1/papers/{PAPER}/transcribe", json=body or None, headers=as_user(client, uid)
    )


def item(client: TestClient, item_id: str) -> dict[str, Any]:
    found = client.get(f"/v1/review/items/{item_id}", headers=as_user(client, "faculty-1"))
    return found.json()  # type: ignore[no-any-return]


def act(client: TestClient, item_id: str, action: str, **body: Any) -> Any:
    version = item(client, item_id)["version"]
    return client.post(
        f"/v1/review/items/{item_id}/{action}",
        json={"version": version, **body},
        headers=as_user(client, "faculty-1"),
    )


def section(prompt: str) -> str:
    found = re.search(r"\(([A-Za-z]+), ([^)]+)\)", prompt)
    assert found is not None
    return f"{found.group(1)}: {found.group(2)}"


def test_a_valid_paper_becomes_three_flagged_subject_items(
    api: TestClient, database_url: str
) -> None:
    with api:
        tools = ready(api)
        requests = api.app.state.gateway.provider.requests  # type: ignore[attr-defined]
        out = run(api, run_cap_usd="1")
        again = run(api)
        state = api.get(f"/v1/papers/{PAPER}/transcription", headers=as_user(api, "faculty-1"))
        maths = item(api, out.json()["subjects"][0]["item_id"])
        page = api.get(f"/v1/papers/{PAPER}/pages/17", headers=as_user(api, "faculty-1"))
        missing = api.get(f"/v1/papers/{PAPER}/pages/31", headers=as_user(api, "faculty-1"))

    assert out.status_code == 200, out.text
    body = out.json()
    assert [(s["subject"], s["status"], s["questions"], s["failed"]) for s in body["subjects"]] == [
        ("Mathematics", "staged", 25, 0),
        ("Physics", "staged", 25, 0),
        ("Chemistry", "staged", 25, 0),
    ]
    assert [[(c["label"], c["first_page"], c["last_page"], c["passed"], c["attempts"])
             for c in s["chunks"]] for s in body["subjects"]] == [
        [("all", 1, 10, True, 1)], [("all", 10, 19, True, 1)], [("all", 19, 30, True, 1)],
    ]  # fmt: skip
    # Q7 uncertain; Q10, 20 (maths), 30, 40, 50 and 60, 70 each have a diagram
    assert [s["flagged"] for s in body["subjects"]] == [3, 3, 2]
    # one call per subject, each with its pages as a PDF, thinking low
    assert sorted(tools.cuts) == [(1, 10), (10, 19), (19, 30)]
    assert len(requests) == 3
    assert {r.thinking_level for r in requests} == {"low"}
    assert {r.documents[0].mime_type for r in requests} == {"application/pdf"}
    assert all("[[paper_transcribe]]" in r.prompt for r in requests)

    assert [s["status"] for s in again.json()["subjects"]] == ["skipped"] * 3
    assert len(requests) == 3  # nothing called again
    assert [(s["subject"], s["state"]) for s in state.json()["subjects"]] == [
        ("Mathematics", "pending"), ("Physics", "pending"), ("Chemistry", "pending"),
    ]  # fmt: skip

    draft = maths["draft"]
    assert (draft["paper_id"], draft["subject"], draft["first_page"], draft["last_page"]) == (
        PAPER, "Mathematics", 1, 10,
    )  # fmt: skip
    q1 = draft["questions"][0]
    assert q1["source_question_id"] == "695278376"
    assert [(o["label"], o["source_option_id"]) for o in q1["options"]] == [
        ("A", "6952781276"), ("B", "6952781277"), ("C", "6952781278"), ("D", "6952781279"),
    ]  # fmt: skip
    assert draft["questions"][20]["options"] == []  # Q21 is numeric
    assert draft["questions"][9]["diagrams"][0]["page"] == 1
    assert [f["code"] for f in maths["flags"]] == ["uncertain", "diagram", "diagram"]
    assert maths["source_ref"] == {
        "kind": "pages",
        "title": "B Tech 4th Apr 2026 Shift 2: Mathematics, pages 1-10",
        "paper_id": PAPER,
        "pages": list(range(1, 11)),
    }
    assert page.status_code == 200
    assert page.headers["content-type"] == "image/png"
    assert pdf.png_size(page.content) == (WIDTH, HEIGHT)
    assert missing.status_code == 404

    assert rows(database_url, "SELECT count(*) FROM paper_pages") == [(30,)]
    assert rows(
        database_url,
        "SELECT subject, chunk, passed, attempts FROM source.transcriptions ORDER BY subject",
    ) == [
        ("Chemistry", "all", True, 1),
        ("Mathematics", "all", True, 1),
        ("Physics", "all", True, 1),
    ]
    assert len(tools.crops) == 7
    assert rows(database_url, "SELECT count(*) FROM questions WHERE NOT fixture") == [(0,)]


def test_approval_writes_approved_questions_that_students_cannot_see(
    api: TestClient, database_url: str
) -> None:
    with api:
        ready(api)
        out = run(api, subjects=["Physics"]).json()
        item_id = out["subjects"][0]["item_id"]
        approved = act(api, item_id, "approve")
        state = api.get(f"/v1/papers/{PAPER}/transcription", headers=as_user(api, "ops-1"))

    assert [s["subject"] for s in out["subjects"]] == ["Physics"]
    assert approved.status_code == 200, approved.text
    assert [(s["subject"], s["state"]) for s in state.json()["subjects"]] == [
        ("Mathematics", "not_started"), ("Physics", "approved"), ("Chemistry", "not_started"),
    ]  # fmt: skip
    questions = rows(
        database_url,
        "SELECT question_id, question_type, section, status, needs_review, answer_status, "
        "correct_answer FROM questions WHERE paper_id = %s ORDER BY order_in_paper",
        PAPER,
    )
    assert len(questions) == 25
    assert questions[0] == (f"{PAPER}_Q026", "MCQ", "Section A", "approved", False, "pending", None)
    assert questions[20][1] == "numeric"
    assert [q[0][-3:] for q in questions if q[4]] == ["030", "040", "050"]  # the diagrams
    options = rows(
        database_url,
        "SELECT option_label, source_option_id, is_correct, position FROM question_options "
        "WHERE question_id = %s ORDER BY position",
        f"{PAPER}_Q026",
    )
    assert [o[0] for o in options] == ["A", "B", "C", "D"]
    assert {o[2] for o in options} == {None}
    assert rows(
        database_url,
        "SELECT kind, page, box IS NOT NULL FROM question_assets WHERE question_id = %s "
        "ORDER BY kind",
        f"{PAPER}_Q030",
    ) == [("diagram", 10, True), ("page_image", 11, False)]  # boxed on the chunk's first page
    raw = rows(database_url, "SELECT count(*), min(approved_by) FROM source.question_text_raw")
    assert raw == [(25, "user:faculty-1")]

    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute("SET ROLE student_api_role")
        seen = conn.execute("SELECT count(*) FROM questions WHERE paper_id = %s", (PAPER,))
        assert seen.fetchone() == (0,)
        options_seen = conn.execute(
            "SELECT count(*) FROM question_options WHERE question_id LIKE %s", (f"{PAPER}%",)
        ).fetchone()
        assert options_seen == (0,)
        conn.execute("RESET ROLE")
        conn.execute(
            "UPDATE questions SET status = 'published' WHERE question_id = %s", (f"{PAPER}_Q026",)
        )
        conn.execute("SET ROLE student_api_role")
        seen = conn.execute("SELECT count(*) FROM questions WHERE paper_id = %s", (PAPER,))
        assert seen.fetchone() == (1,)
        options_seen = conn.execute(
            "SELECT count(*) FROM question_options WHERE question_id LIKE %s", (f"{PAPER}%",)
        ).fetchone()
        assert options_seen == (4,)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT count(*) FROM source.transcriptions")


def whole_physics_fails(request: ProviderRequest) -> ProviderResponse:
    reply = json.loads(transcribe(request))
    if "(Physics, Section A and Section B)" in request.prompt:
        reply["questions"] = reply["questions"][:-1]  # drops Q50 every time
    return json_response(reply)


class Together(Tools):
    """Cuts for Physics' two sections wait for each other: they only pass if read at once."""

    def __init__(self) -> None:
        super().__init__()
        self.both = threading.Barrier(2, timeout=10)

    def cut(self, data: bytes, first: int, last: int) -> bytes:
        if (first, last) in ((10, 17), (17, 19)):
            self.both.wait()  # raises BrokenBarrierError if the sections ran one after another
        return super().cut(data, first, last)


def test_a_failing_subject_shrinks_to_its_sections(api: TestClient, database_url: str) -> None:
    with api:
        ready(api, Together())
        requests = script(api, whole_physics_fails)
        out = run(api, subjects=["Physics"]).json()
        physics = item(api, out["subjects"][0]["item_id"])

    chunks = out["subjects"][0]["chunks"]
    assert [(c["label"], c["passed"], c["attempts"]) for c in chunks] == [
        ("all", False, 2),  # the first answer and its repair
        ("Section A", True, 1),
        ("Section B", True, 1),
    ]
    assert out["subjects"][0]["failed"] == 0
    assert [section(r.prompt) for r in requests[:2]] == ["Physics: Section A and Section B"] * 2
    # the sections are read in parallel (Together), so either may reach the model first
    assert sorted(section(r.prompt) for r in requests[2:]) == [
        "Physics: Section A",
        "Physics: Section B",
    ]
    assert "[[build_repair]]" in requests[1].prompt
    assert requests[1].documents
    assert sum(f["code"] == "retried" for f in physics["flags"]) == 25
    assert sorted(
        rows(
            database_url,
            "SELECT chunk, passed, jsonb_array_length(violations) FROM source.transcriptions",
        )
    ) == [("Section A", True, 0), ("Section B", True, 0), ("all", False, 1)]


def test_a_request_that_runs_out_of_time_comes_back_partial_and_the_next_carries_on(
    api: TestClient, database_url: str
) -> None:
    with api:
        ready(api)
        requests = script(api, whole_physics_fails)
        api.app.state.transcriber.budget_s = 0  # type: ignore[attr-defined]
        first = run(api, subjects=["Physics"]).json()["subjects"][0]
        calls_first = len(requests)
        second = run(api, subjects=["Physics"]).json()["subjects"][0]
        states = api.get(f"/v1/papers/{PAPER}/transcription", headers=as_user(api, "ops-1")).json()

    # 1st request: the whole subject and its repair, then out of time; nothing staged
    assert (first["status"], first["item_id"], first["reason"]) == (
        "partial",
        None,
        "time budget reached; run again to continue (finished calls replay from the cache)",
    )
    assert [(c["label"], c["passed"], c["attempts"]) for c in first["chunks"]] == [
        ("all", False, 2)
    ]
    assert calls_first == 2
    # 2nd request: the whole subject replays free from the cache, then both sections are read
    assert second["status"] == "staged"
    assert second["item_id"]
    assert [(c["label"], c["passed"]) for c in second["chunks"]] == [
        ("all", False),
        ("Section A", True),
        ("Section B", True),
    ]
    assert second["chunks"][0]["cost_usd"] == "0"
    assert len(requests) == 4  # only the two sections reached the model
    physics = next(s for s in states["subjects"] if s["subject"] == "Physics")
    assert physics["state"] == "pending"
    assert rows(database_url, "SELECT count(*) FROM review_items WHERE kind = 'paper_subject'") == [
        (1,)
    ]


def test_what_cannot_be_read_goes_to_faculty_flagged_and_must_be_fixed(
    api: TestClient, database_url: str
) -> None:
    def never_reads_q33(request: ProviderRequest) -> ProviderResponse:
        reply = json.loads(transcribe(request))
        reply["questions"] = [q for q in reply["questions"] if q["question_number"] != 33]
        return json_response(reply if reply["questions"] else {"questions": []})

    with api:
        ready(api)
        script(api, never_reads_q33)
        out = run(api, subjects=["Physics"]).json()
        item_id = out["subjects"][0]["item_id"]
        physics = item(api, item_id)
        as_is = act(api, item_id, "approve")
        draft = physics["draft"]
        q33 = next(q for q in draft["questions"] if q["number"] == 33)
        q33["question_text"] = "A wire of length $L$ is bent into a circle."
        q33["options"] = [o | {"text": f"${o['label']}$"} for o in q33["options"]]
        q33["uncertain"] = False
        edited = act(api, item_id, "edit", payload=draft)

    labels = [c["label"] for c in out["subjects"][0]["chunks"]]
    # all → Section A → its halves → the half holding Q33 halves until Q33 stands alone
    assert labels[:4] == ["all", "Section A", "Section A 1/2", "Section A 1/2 1/2"]
    assert labels[-1] == "Section B"
    assert out["subjects"][0]["failed"] == 1
    flags = [f for f in physics["flags"] if f["field"] == "questions[33]"]
    assert {f["code"] for f in flags} in ({"expected"}, {"schema"})
    assert all(f["message"].startswith("not transcribed") for f in flags)
    assert q33["number"] == 33
    assert q33["source_question_id"]
    assert as_is.status_code == 422  # the empty question cannot be approved as it stands
    assert "question text is empty" in as_is.json()["detail"]
    assert edited.status_code == 200, edited.text
    assert rows(
        database_url,
        "SELECT question_text, needs_review FROM questions WHERE question_id = %s",
        f"{PAPER}_Q033",
    ) == [("A wire of length $L$ is bent into a circle.", True)]


def test_edits_are_checked_and_must_match_the_layout(api: TestClient) -> None:
    with api:
        ready(api)
        item_id = run(api, subjects=["Chemistry"]).json()["subjects"][0]["item_id"]
        draft = item(api, item_id)["draft"]
        broken = json.loads(json.dumps(draft))
        broken["questions"][0]["question_text"] = "Find $x"
        latex = act(api, item_id, "edit", payload=broken)
        moved = json.loads(json.dumps(draft))
        moved["questions"][0]["options"][0]["source_option_id"] = "999"
        layout = act(api, item_id, "edit", payload=moved)
        rejected = act(api, item_id, "reject", reason="Garbled", reason_code="unclear_wording")
        retried = run(api, subjects=["Chemistry"])

    assert latex.status_code == 422
    assert "odd number of $ delimiters" in latex.json()["detail"]
    assert layout.status_code == 422
    assert "no longer match the paper's layout" in layout.json()["detail"]
    assert rejected.status_code == 200
    assert retried.json()["subjects"][0]["status"] == "staged"  # a rejected subject runs again


def test_a_bad_diagram_box_keeps_the_page_image(api: TestClient) -> None:
    def bad_boxes(request: ProviderRequest) -> ProviderResponse:
        reply = json.loads(transcribe(request))
        for q in reply["questions"]:
            if q["diagrams"]:
                q["diagrams"] = (
                    [{"page": 99, "box": [1, 2, 3, 4]}]
                    if q["question_number"] == 10
                    else [{"page": 1, "box": [500, 0, 400, 10]}]
                )
        return json_response(reply)

    with api:
        tools = ready(api)
        script(api, bad_boxes)
        out = run(api, subjects=["Mathematics"]).json()
        maths = item(api, out["subjects"][0]["item_id"])

    assert tools.crops == []
    codes = [(f["field"], f["code"]) for f in maths["flags"]]
    assert ("questions[10]", "diagram_box") in codes
    assert ("questions[20]", "diagram_box") in codes
    assert maths["draft"]["questions"][9]["diagrams"] == []


def test_roles_states_and_unknown_papers(api: TestClient, database_url: str) -> None:
    with api:
        ops = as_user(api, "ops-1")
        assert upload(api, "ops-1", fake_pdf(PAPER)).status_code == 201
        not_valid = run(api)
        api.post(f"/v1/papers/{PAPER}/parse", headers=ops)
        api.post(f"/v1/papers/{PAPER}/validate", headers=ops)
        faculty = run(api, "faculty-1")
        unknown = api.post("/v1/papers/NOPE/transcribe", headers=ops)
        bad_subject = run(api, subjects=["Biology"])
        no_page = api.get(f"/v1/papers/{PAPER}/pages/0", headers=ops)
        unknown_state = api.get("/v1/papers/NOPE/transcription", headers=ops)

    assert not_valid.status_code == 409
    assert not_valid.json()["code"] == "not_valid"
    assert faculty.status_code == 403
    assert unknown.status_code == 404
    assert bad_subject.status_code == 422
    assert no_page.status_code == 422
    assert unknown_state.status_code == 404


def test_the_store_keeps_pages_and_diagrams(api: TestClient, tmp_path: Path) -> None:
    with api:
        ready(api)
        run(api, subjects=["Mathematics"])
    store = tmp_path / "store"
    assert len(list((store / "pages").rglob("*.png"))) == 30
    assert sorted(p.name for p in (store / "diagrams").rglob("*.png")) == ["010-1.png", "020-1.png"]


def test_a_paper_in_the_store_is_imported_once(api: TestClient, tmp_path: Path) -> None:
    store = tmp_path / "store"
    (store / "incoming").mkdir(parents=True)
    (store / "incoming" / "4s2.pdf").write_bytes(fake_pdf(PAPER))
    (store / "incoming" / "notes.txt").write_text("x")
    uri = (store / "incoming" / "4s2.pdf").resolve().as_uri()
    with api:
        ops = as_user(api, "ops-1")
        first = api.post("/v1/papers/import", json={"uri": uri}, headers=ops)
        again = api.post("/v1/papers/import", json={"uri": uri}, headers=ops)
        missing = api.post(
            "/v1/papers/import", json={"uri": uri.replace("4s2", "nope")}, headers=ops
        )
        outside = api.post("/v1/papers/import", json={"uri": "file:///etc/passwd.pdf"}, headers=ops)
        text = api.post(
            "/v1/papers/import", json={"uri": uri.replace("4s2.pdf", "notes.txt")}, headers=ops
        )
        faculty = api.post(
            "/v1/papers/import", json={"uri": uri}, headers=as_user(api, "faculty-1")
        )

    assert first.status_code == 201, first.text
    assert (first.json()["paper_id"], first.json()["filename"]) == (PAPER, "4s2.pdf")
    assert again.status_code == 200
    assert again.json()["paper_id"] == PAPER
    assert missing.status_code == 404
    assert outside.status_code == 422
    assert outside.json()["code"] == "not_in_store"
    assert text.status_code == 415
    assert faculty.status_code == 403


def test_a_resumed_request_reuses_recorded_failures_that_the_cache_never_held(
    api: TestClient,
) -> None:
    """Live on 5 Dec: a chunk whose answer is not valid JSON is refused by the gateway and so
    never enters the result cache; each `partial` request paid for it again. A resumed
    request now takes every chunk this transcription already recorded, passed or failed,
    from `source.transcriptions` at no cost."""

    def whole_physics_is_garbled(request: ProviderRequest) -> ProviderResponse:
        if "(Physics, Section A and Section B)" in request.prompt:
            return ProviderResponse('{"questions": [ {"question_number": 26, ', "STOP", 9, 0, 9, 0)
        return json_response(json.loads(transcribe(request)))

    with api:
        ready(api)
        requests = script(api, whole_physics_is_garbled)
        api.app.state.transcriber.budget_s = 0  # type: ignore[attr-defined]
        first = run(api, subjects=["Physics"]).json()["subjects"][0]
        calls_first = len(requests)
        second = run(api, subjects=["Physics"]).json()["subjects"][0]

    assert first["status"] == "partial"
    assert [(c["label"], c["passed"]) for c in first["chunks"]] == [("all", False)]
    assert second["status"] == "staged"
    assert second["chunks"][0]["label"] == "all"
    assert second["chunks"][0]["cost_usd"] == "0"
    assert len(requests) - calls_first == 2  # only the two sections reached the model


def no_waits(client: TestClient) -> None:
    client.app.state.gateway.retry_policy = RetryPolicy(3, 0, 0)  # type: ignore[attr-defined]


def test_a_chunk_the_model_cannot_answer_in_time_shrinks(
    api: TestClient, database_url: str
) -> None:
    """Live on 7 Dec: 5 April Shift 2 Chemistry, read whole, timed out on every try and the
    request failed with 504. A timed-out chunk now counts as failed, is recorded, and shrinks."""

    def whole_physics_is_slow(request: ProviderRequest) -> ProviderResponse:
        if "(Physics, Section A and Section B)" in request.prompt:
            raise TimedOut("gemini-3.8-flash", 60)
        return json_response(json.loads(transcribe(request)))

    with api:
        ready(api)
        no_waits(api)
        requests = script(api, whole_physics_is_slow)
        out = run(api, subjects=["Physics"])

    assert out.status_code == 200, out.text
    physics = out.json()["subjects"][0]
    assert physics["status"] == "staged"
    assert [(c["label"], c["passed"], c["attempts"]) for c in physics["chunks"]] == [
        ("all", False, 0),
        ("Section A", True, 1),
        ("Section B", True, 1),
    ]
    assert len(requests) == 3 + 2  # the gateway's three tries, then the two sections
    assert sorted(
        rows(
            database_url,
            "SELECT chunk, passed, violations->0->>'rule' FROM source.transcriptions",
        )
    ) == [("Section A", True, None), ("Section B", True, None), ("all", False, "timeout")]


def test_one_question_that_times_out_is_an_outage(api: TestClient, database_url: str) -> None:
    """A chunk shrinks only so far: a single question the model cannot answer in time stops
    the request (504), rather than staging a subject of empty questions."""

    def question_50_is_slow(request: ProviderRequest) -> ProviderResponse:
        if "50 numeric" in request.prompt:
            raise TimedOut("gemini-3.8-flash", 60)
        return json_response(json.loads(transcribe(request)))

    with api:
        ready(api)
        no_waits(api)
        # The breaker stays out of it: the chunks holding question 50 time out while their
        # siblings succeed concurrently, so whether 5 timeouts land in a row (and the breaker
        # opens mid-request, a 503) depended on database timing. That was the flake (v0.49).
        # The breaker opening on timeouts is tested in tests/resilience.
        api.app.state.gateway.breaker_policy = BreakerPolicy(  # type: ignore[attr-defined]
            consecutive_failures=10_000, failure_rate=2.0
        )
        script(api, question_50_is_slow)
        out = run(api, subjects=["Physics"])

    assert out.status_code == 504, out.text
    assert out.json()["code"] == "model_timeout"
    assert rows(database_url, "SELECT count(*) FROM review_items WHERE kind = 'paper_subject'") == [
        (0,)
    ]  # nothing was staged
