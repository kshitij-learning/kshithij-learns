"""B14 over HTTP on a real database: approved questions are hashed and embedded; an exact
duplicate (the same question with other LaTeX spacing) and near duplicates (vectors over the
threshold) are flagged, never merged; re-runs add nothing; calibration reports where one
question read twice separates from different questions."""

import hashlib
import json
from typing import Any

from fastapi.testclient import TestClient

from kshitij.llm.fake import json_response, transcribe
from kshitij.llm.types import EmbedRequest, EmbedResponse, ProviderRequest, ProviderResponse
from kshitij.papers.dedupe import THRESHOLD, normalise, text_hash
from tests.papers.test_papers_api import api, as_user, rows
from tests.papers.test_transcription_api import act, ready, run, script

__all__ = ["api"]
Q26 = "If $f(x) = x^{2}$ and $g(x) = 2x$, find $(f \\circ g)(3)$."


def test_the_hash_ignores_latex_spacing_case_and_option_order() -> None:
    assert normalise("Find  $x$ if\\, $x^2 = 4$") == normalise("find x if$x^2=4$")
    assert text_hash(Q26, ["1", "2"]) == text_hash(Q26.replace(" ", "\\,"), ["2", "1"])
    assert text_hash(Q26, ["1", "2"]) != text_hash(Q26, ["1", "3"])


def prefix_vector(request: EmbedRequest) -> EmbedResponse:
    """Texts that share their first 32 normalised characters point almost the same way
    (similarity ~0.99); others are orthogonal. The same text gives the same vector."""
    text = normalise(request.text)
    v = [0.0] * request.dimensions

    def slot(s: str, size: int) -> int:
        return int(hashlib.sha256(s.encode()).hexdigest(), 16) % size

    v[slot(text[:32], 700)] = 1.0
    v[700 + slot(text, 60)] = 0.1
    return EmbedResponse(v, 10)


def physics_with_duplicates(request: ProviderRequest) -> ProviderResponse:
    reply = json.loads(transcribe(request))
    for q in reply["questions"]:
        if q["question_number"] in (26, 27):
            q["question_text"] = Q26 if q["question_number"] == 26 else Q26.replace(" ", "  ")
            q["options"] = ["$36$", "$18$", "$12$", "$9$"]
        if q["question_number"] == 28:
            q["question_text"] = Q26 + " Then find $(g \\circ f)(3)$."
    return json_response(reply)


def approved_physics(client: TestClient, fn: Any = physics_with_duplicates) -> None:
    ready(client)
    script(client, fn)
    client.app.state.gateway.provider.embed_script = prefix_vector  # type: ignore[attr-defined]
    item_id = run(client, subjects=["Physics"]).json()["subjects"][0]["item_id"]
    assert act(client, item_id, "approve").status_code == 200


def dedupe(client: TestClient, **body: Any) -> Any:
    return client.post("/v1/dedupe/run", json=body or None, headers=as_user(client, "ops-1"))


def test_exact_and_near_duplicates_are_flagged_once(api: TestClient, database_url: str) -> None:
    with api:
        approved_physics(api)
        first = dedupe(api)
        again = dedupe(api)
        strict = dedupe(api, threshold=0.999)
        flagged = api.get("/v1/dedupe/pairs", headers=as_user(api, "faculty-1"))
        student = api.get("/v1/dedupe/pairs", headers=as_user(api, "student-1"))
        faculty_run = api.post("/v1/dedupe/run", headers=as_user(api, "faculty-1"))

    assert first.status_code == 200, first.text
    body = first.json()
    assert (body["hashed"], body["embedded"], body["threshold"]) == (25, 25, THRESHOLD)
    assert [(p["question_id"], p["duplicate_of"]) for p in body["exact"]] == [
        ("JEE_APR26_4S2_Q027", "JEE_APR26_4S2_Q026")
    ]
    assert [(p["question_id"], p["duplicate_of"]) for p in body["near"]] == [
        ("JEE_APR26_4S2_Q028", "JEE_APR26_4S2_Q026"),
        ("JEE_APR26_4S2_Q028", "JEE_APR26_4S2_Q027"),
    ]
    assert all(THRESHOLD <= p["similarity"] < 1 for p in body["near"])
    assert again.json()["exact"] == again.json()["near"] == []  # nothing twice
    assert again.json()["embedded"] == 0  # vectors are current
    assert strict.json()["near"] == []
    assert len(flagged.json()["pairs"]) == 3
    assert {p["status"] for p in flagged.json()["pairs"]} == {"flagged"}
    assert student.status_code == faculty_run.status_code == 403
    # flagged, never merged: all 25 questions are still there
    assert rows(database_url, "SELECT count(*) FROM questions WHERE text_hash IS NOT NULL") == [
        (25,)
    ]


def test_calibration_separates_one_question_read_twice_from_different_ones(
    api: TestClient,
) -> None:
    def reread(request: ProviderRequest) -> ProviderResponse:
        reply = json.loads(transcribe(request))
        if "(Physics, Section A and Section B)" in request.prompt:
            reply["questions"] = reply["questions"][:-1]  # the whole subject fails
        elif "(Physics, Section A)" in request.prompt:
            for q in reply["questions"]:  # the section read words it a little differently
                q["question_text"] += " Give the answer in SI units."
        return json_response(reply)

    with api:
        approved_physics(api, reread)
        found = api.post(
            "/v1/dedupe/calibrate",
            json={"paper_ids": ["JEE_APR26_4S2"]},
            headers=as_user(api, "ops-1"),
        )

    assert found.status_code == 200, found.text
    body = found.json()
    assert len(body["same"]) == 20  # Section A (Q26-Q45) read by 'all' and again alone
    assert len(body["different"]) == 20
    assert min(body["same"]) > 0.95
    assert max(body["different"]) < 0.2
    assert body["suggested"] == round((min(body["same"]) + max(body["different"])) / 2, 4)
