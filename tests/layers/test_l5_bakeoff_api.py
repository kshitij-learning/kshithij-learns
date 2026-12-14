"""B23 over HTTP on a real database, on the fake model: L5 after L9 core and the vocabulary
lock, with its evidence checked; then the bake-off, blind review, golden-set recall, scoring
by the rule fixed before the run, and promotion of the chosen arm without a second call."""

import asyncio
import collections
import dataclasses
import json

import psycopg
import pytest
from fastapi.testclient import TestClient

from kshitij.llm.fake import canned
from kshitij.llm.types import ProviderError, ProviderRequest, ProviderResponse
from kshitij.resilience.bulkhead import Bulkhead
from tests.layers.test_l1_api import A, B
from tests.layers.test_l2_l4_api import approve_all, generate, prompts, setup
from tests.layers.test_l9_vocabulary_api import propose, through_l4
from tests.papers.test_papers_api import api, as_user, rows
from tests.papers.test_transcription_api import act, item, script

__all__ = ["api"]
EXTRA = "The student calls every conic with eccentricity one a circle instead of a parabola."
OLD_MISS = "The student adds the focal distances of a hyperbola instead of subtracting them."


def keyed(database_url: str) -> None:
    """Q1 (A's approved MCQ) gets its key; Q3, also A's, is approved but its key is pending."""
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute("UPDATE questions SET answer_status = 'nta_key' WHERE question_id = 'Q1'")
        conn.execute(
            "INSERT INTO questions (question_id, exam_type, subject, question_text, "
            "question_type, order_in_paper, section, primary_concept_id, status) VALUES "
            "('Q3', 'jee_mains', 'Mathematics', 'A question whose key is pending.', 'MCQ', 2, "
            "'Section A', %s, 'approved')",
            (A,),
        )


def locked(client: TestClient) -> None:
    through_l4(client)
    approve_all(client, generate(client, "L9"))
    assert act(client, str(propose(client).json()["item_id"]), "approve").status_code == 200


def test_l5_waits_for_the_lock_and_checks_its_evidence(api: TestClient, database_url: str) -> None:
    setup(database_url)
    keyed(database_url)
    with api:
        requests = script(api, canned)
        through_l4(api)
        approve_all(api, generate(api, "L9"))
        before = api.post("/v1/layers/L5/generate", json={"scope_id": "MAT.C"},
                          headers=as_user(api, "ops-1"))  # fmt: skip
        assert act(api, str(propose(api).json()["item_id"]), "approve").status_code == 200
        l5 = generate(api, "L5")
        a5, b5 = str(l5[A]["item_id"]), str(l5[B]["item_id"])
        b_draft = item(api, b5)["draft"]
        borrowed = act(api, b5, "edit", payload={**b_draft, "misconceptions": [
            {**b_draft["misconceptions"][0], "paper_evidence": ["Q1"]}]})  # fmt: skip
        invented = act(api, b5, "edit", payload={**b_draft, "misconceptions": [
            {**b_draft["misconceptions"][0], "trigger_features": ["made_up"]}]})  # fmt: skip
        approved = act(api, a5, "approve")
        record = api.get(f"/v1/layers/L5/{A}", headers=as_user(api, "faculty-1")).json()
        again = generate(api, "L5", regenerate=True)
        a_draft = item(api, str(again[A]["item_id"]))["draft"]
        fewer = act(
            api,
            str(again[A]["item_id"]),
            "edit",
            payload={**a_draft, "misconceptions": a_draft["misconceptions"][:2]},
        )

    # the hard gate (doc 10 §6), in code: no L5 call before the vocabulary is locked
    assert before.status_code == 409
    assert before.json()["code"] == "vocabulary_not_locked"
    assert (l5[A]["status"], l5[B]["status"]) == ("staged", "staged")
    assert [f["code"] for f in l5[B]["flags"]] == ["no_evidence"]
    prompt = next(p for p in prompts(requests, "L5") if f"Concept: {A}" in p)
    assert "QUESTION Q1 (" in prompt
    assert "A) $x > 0$   [wrong]" in prompt
    assert "Q3" not in prompt  # its key is pending: it cannot show a wrong answer
    assert "Locked trigger vocabulary v1" in prompt
    assert "- domain_condition: " in prompt
    # a faculty edit passes the same checks: evidence from another concept, an unlocked token
    assert borrowed.status_code == 422
    assert "'Q1' is not a keyed past question of this concept" in borrowed.text
    assert invented.status_code == 422
    assert "'made_up' is not in locked vocabulary v1" in invented.text
    # approval writes the records, their links and tokens
    assert approved.status_code == 200, approved.text
    assert record["record"]["misconceptions"][0]["paper_evidence"] == ["Q1"]
    assert record["record"]["misconceptions"][0]["trigger_features"] == ["domain_condition"]
    # re-approval replaces the concept's set
    assert fewer.status_code == 200, fewer.text
    assert rows(
        database_url,
        "SELECT m.misconception_id, m.severity_basis, m.evidence_question_ids, m.approved_by "
        "FROM misconceptions m JOIN misconception_concept_links l USING (misconception_id) "
        "WHERE l.concept_id = %s ORDER BY m.position",
        A,
    ) == [
        (f"MIS.{A}.01", "estimated", ["Q1"], "faculty-1"),
        (f"MIS.{A}.02", "estimated", [], "faculty-1"),
    ]
    assert rows(database_url, "SELECT count(*) FROM trigger_features WHERE misconception_id = %s",
                f"MIS.{A}.03") == [(0,)]  # fmt: skip


def two_models(request: ProviderRequest) -> ProviderResponse:
    """Argon's L5 has one more record than Flash's."""
    out = canned(request)
    if "[[layer_l5]]" in request.prompt and request.model == "gemini-4-argon":
        data = json.loads(out.text)
        data["misconceptions"].append(
            {**data["misconceptions"][1], "statement": EXTRA, "correct_conception": "A conic "
             "with eccentricity one is a parabola; a circle has eccentricity zero."}
        )  # fmt: skip
        return dataclasses.replace(out, text=json.dumps(data))
    return out


def arm(database_url: str, concept: str, tier: str) -> str:
    found = rows(database_url, "SELECT item_id FROM eval.l5_bakeoff WHERE concept_id = %s "
                 "AND tier = %s", concept, tier)  # fmt: skip
    return str(found[0][0])


def legacy(client: TestClient) -> str:
    data = (
        "legacy_id,old_node,statement,faculty_approved\n"
        f'OLD.1,MAT.CON.3,"{EXTRA}",yes\nOLD.2,MAT.CON.7,"{OLD_MISS}",yes\n'
    ).encode()
    store = client.app.state.intake.store  # type: ignore[attr-defined]
    return str(asyncio.run(store.put("legacy/conics.csv", data, "text/csv")))


def test_the_bakeoff_is_blind_scored_by_its_rule_and_promoted(
    api: TestClient, database_url: str
) -> None:
    setup(database_url)
    keyed(database_url)
    with api:
        requests = script(api, two_models)
        locked(api)
        ops = as_user(api, "ops-1")
        refused = api.post("/v1/l5/bakeoff", json={"scope_id": "MAT.C"},
                           headers=as_user(api, "faculty-1"))  # fmt: skip
        started = api.post("/v1/l5/bakeoff", json={"scope_id": "MAT.C"}, headers=ops)
        run_id = started.json()["run_id"]
        written_by_run = rows(database_url, "SELECT count(*) FROM misconceptions WHERE NOT fixture")
        blind = item(api, arm(database_url, A, "author"))
        early = api.post(f"/v1/l5/bakeoff/{run_id}/score", headers=ops)
        no_set = api.post(f"/v1/l5/bakeoff/{run_id}/recall", json={}, headers=ops)
        uri = legacy(api)
        not_admin = api.post(
            "/v1/eval/legacy-bank/import",
            headers=as_user(api, "ops-1"),
            json={"uri": uri, "subject": "Mathematics", "scope_id": "MAT.C"},
        )
        loaded = api.post(
            "/v1/eval/legacy-bank/import",
            headers=as_user(api, "admin-1"),
            json={"uri": uri, "subject": "Mathematics", "scope_id": "MAT.C"},
        )
        reloaded = api.post(
            "/v1/eval/legacy-bank/import",
            headers=as_user(api, "admin-1"),
            json={"uri": uri, "subject": "Mathematics", "scope_id": "MAT.C"},
        )
        # blind review: Flash's A approved, B rejected; Argon's A edited, B approved
        assert act(api, arm(database_url, A, "reason"), "approve").status_code == 200
        assert act(api, arm(database_url, B, "reason"), "reject", reason="vague",
                   reason_code="unclear_wording").status_code == 200  # fmt: skip
        records = blind["draft"]["misconceptions"]
        edited = [records[0], {**records[1], "statement": records[1]["statement"].replace(
            "The student", "A student")}, records[3]]  # fmt: skip
        assert (
            act(
                api,
                arm(database_url, A, "author"),
                "edit",
                payload={**blind["draft"], "misconceptions": edited},
            ).status_code
            == 200
        )
        assert act(api, arm(database_url, B, "author"), "approve").status_code == 200
        recall = api.post(f"/v1/l5/bakeoff/{run_id}/recall", json={}, headers=ops)
        confirmed = act(api, str(recall.json()["item_id"]), "approve")
        scored = api.post(f"/v1/l5/bakeoff/{run_id}/score", headers=ops)
        promoted = api.post(f"/v1/l5/bakeoff/{run_id}/promote", headers=ops)
        twice = api.post(f"/v1/l5/bakeoff/{run_id}/promote", headers=ops)
        read = api.get(f"/v1/l5/bakeoff/{run_id}", headers=ops).json()
        staged = {s["concept_id"]: s["item_id"] for s in promoted.json()["staged"]}
        promoted_a = item(api, staged[A])
        written = act(api, staged[A], "approve")
        chain = api.get(f"/v1/decisions/explain?entity=misconceptions:{A}",
                        headers=as_user(api, "faculty-1")).json()  # fmt: skip

    assert refused.status_code == 403
    assert started.status_code == 200, started.text
    out = started.json()
    assert [(a["concept_id"], a["status"]) for a in out["arms"]] == [
        (A, "staged"), (A, "staged"), (B, "staged"), (B, "staged")
    ]  # fmt: skip
    assert {a["label"] for a in out["arms"] if a["concept_id"] == A} == {"A", "B"}
    assert all(
        set(a) == {"concept_id", "label", "status", "attempts", "item_id"} for a in out["arms"]
    )  # no model behind a label
    assert out["rule"].startswith("Choose Gemini 3.8 Flash (reason) unless")
    # each arm called once per concept on its own model, no escalation, nothing written
    models = [r.model for r in requests if "[[layer_l5]]" in r.prompt]
    assert sorted(models) == ["gemini-3.8-flash"] * 2 + ["gemini-4-argon"] * 2
    assert written_by_run == [(0,)]
    # the blind item names no model
    assert blind["kind"] == "l5_bakeoff"
    assert blind["layer"] is None
    assert set(blind["draft"]) == {"arm", "concept_id", "misconceptions", "vocabulary_gaps"}
    assert "argon" not in json.dumps(blind).lower()
    assert "flash" not in json.dumps(blind).lower()
    assert early.status_code == 409
    assert early.json()["code"] == "not_judged"
    assert no_set.status_code == 409
    assert no_set.json()["code"] == "no_golden_set"
    # the golden set: admin only, loaded once
    assert not_admin.status_code == 403
    assert loaded.json() == {"scope_id": "MAT.C", "added": 2, "already_loaded": 0}
    assert reloaded.json() == {"scope_id": "MAT.C", "added": 0, "already_loaded": 2}
    # recall: OLD.1 is the record only Argon wrote; OLD.2 is found by neither
    measured = recall.json()["measured"]
    assert (measured["reason"]["recovered"], measured["author"]["recovered"]) == (0, 1)
    assert measured["author_only"] == ["OLD.1"]
    assert confirmed.status_code == 200, confirmed.text
    # verdicts per record, then the rule
    assert scored.status_code == 200, scored.text
    report = scored.json()
    assert report["reason"] | {"cost_usd": "x"} == {
        "concepts": 2, "failed_checks": [], "records": 6, "accept": 3, "edit": 0, "reject": 3,
        "added": 0, "accept_rate": 0.5, "cost_usd": "x",
    }  # fmt: skip
    assert (report["author"]["accept"], report["author"]["edit"], report["author"]["reject"]) == (
        6, 1, 1
    )  # fmt: skip
    assert report["chosen_tier"] == "author"
    assert "more than 10 points below" in report["why"]
    assert "OLD.1" in report["why"]
    # promotion stages the reviewed records as layer_l5 items, with no further call
    assert promoted.status_code == 200, promoted.text
    assert (promoted.json()["tier"], promoted.json()["left"]) == ("author", [])
    assert len([r for r in requests if "[[layer_l5]]" in r.prompt]) == 4
    assert promoted_a["kind"] == "layer_l5"
    assert "arm" not in promoted_a["draft"]
    assert len(promoted_a["draft"]["misconceptions"]) == 3
    assert [f["code"] for f in promoted_a["flags"]] == ["bakeoff"]
    assert "2 accept, 1 edit, 1 reject" in promoted_a["flags"][0]["message"]
    assert twice.status_code == 409
    assert twice.json()["code"] == "promoted"
    assert read["promoted"]
    assert read["scored"]["chosen_tier"] == "author"
    assert read["judged"] == read["to_judge"] == 4
    assert written.status_code == 200, written.text
    # promote logs where the concept's L5 came from, so explain counts its bake-off (v0.48)
    label = rows(database_url, "SELECT label FROM eval.l5_bakeoff WHERE run_id = %s AND "
                 "concept_id = %s AND tier = 'author'", run_id, A)[0][0]  # fmt: skip
    assert rows(database_url, "SELECT inputs_ref, alternatives FROM decision_log WHERE kind = "
                "'bakeoff_promote' AND entity_id = %s", A) == [
        ([f"l5_bakeoff:{A}"], {"run_id": run_id, "label": label, "tier": "author"})
    ]  # fmt: skip
    reached = {f"{e['entity_type']}:{e['entity_id']}": e for e in chain["entities"]}
    assert reached[f"l5_bakeoff:{A}"]["calls"] == 2  # both arms
    assert rows(database_url, "SELECT count(*) FROM misconception_concept_links "
                "WHERE concept_id = %s", A) == [(3,)]  # fmt: skip
    # the golden set never reaches a prompt, and no student can read the eval schema
    assert not any(OLD_MISS in r.prompt or EXTRA in r.prompt for r in requests)
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute("SET ROLE student_api_role")
        for table in ("eval.legacy_bank", "eval.l5_bakeoff", "misconceptions"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(f"SELECT count(*) FROM {table}")  # noqa: S608 - fixed names


def test_a_bakeoff_needs_approved_l9(api: TestClient, database_url: str) -> None:
    setup(database_url)
    with api:
        script(api, canned)
        through_l4(api)
        early = api.post("/v1/l5/bakeoff", json={"scope_id": "MAT.C"},
                         headers=as_user(api, "ops-1"))  # fmt: skip
        missing = api.get("/v1/l5/bakeoff/L5-none", headers=as_user(api, "ops-1"))
    assert early.status_code == 409
    assert early.json()["code"] == "not_ready"
    assert missing.status_code == 404


def one_argon_at_a_time(client: TestClient) -> collections.Counter[str]:
    """Argon's route and bulkhead allow one call; every model call takes a moment, so arms
    overlap. Returns the peak number of calls in flight per model."""
    gateway = client.app.state.gateway  # type: ignore[attr-defined]
    gateway.routes["author"] = gateway.routes["author"].model_copy(update={"max_concurrent": 1})
    gateway.bulkheads["author"] = Bulkhead("author", 1)
    provider = gateway.provider
    plain = provider.generate
    flying: collections.Counter[str] = collections.Counter()
    peak: collections.Counter[str] = collections.Counter()

    async def slow(request: ProviderRequest) -> ProviderResponse:
        flying[request.model] += 1
        peak[request.model] = max(peak[request.model], flying[request.model])
        try:
            await asyncio.sleep(0.02)
            return await plain(request)  # type: ignore[no-any-return]
        finally:
            flying[request.model] -= 1

    provider.generate = slow
    return peak


def test_each_arm_waits_for_its_own_model(api: TestClient, database_url: str) -> None:
    """The first live run (11 Dec 2026) let 4 Argon calls start against a bulkhead of 2."""
    setup(database_url)
    keyed(database_url)
    with api:
        script(api, two_models)
        locked(api)
        peak = one_argon_at_a_time(api)
        started = api.post("/v1/l5/bakeoff", json={"scope_id": "MAT.C"},
                           headers=as_user(api, "ops-1"))  # fmt: skip
    assert started.status_code == 200, started.json()
    assert len(started.json()["arms"]) == 4
    assert peak["gemini-4-argon"] == 1
    assert peak["gemini-3.8-flash"] == 2  # Flash's arms still run side by side


def test_a_failed_arm_voids_the_run(api: TestClient, database_url: str) -> None:
    def argon_fails_on_b(request: ProviderRequest) -> ProviderResponse:
        if request.model == "gemini-4-argon" and f"Concept: {B}" in request.prompt:
            raise ProviderError(400, False, "refused")
        return two_models(request)

    setup(database_url)
    keyed(database_url)
    with api:
        script(api, argon_fails_on_b)
        locked(api)
        ops = as_user(api, "ops-1")
        failed = api.post("/v1/l5/bakeoff", json={"scope_id": "MAT.C"}, headers=ops)
        runs = api.get("/v1/l5/bakeoff", params={"scope_id": "MAT.C"}, headers=ops).json()
        run_id = runs[0]["run_id"]
        read = api.get(f"/v1/l5/bakeoff/{run_id}", headers=ops).json()
        scored = api.post(f"/v1/l5/bakeoff/{run_id}/score", headers=ops)
        promoted = api.post(f"/v1/l5/bakeoff/{run_id}/promote", headers=ops)
        recall = api.post(f"/v1/l5/bakeoff/{run_id}/recall", json={}, headers=ops)
        again = api.post(f"/v1/l5/bakeoff/{run_id}/void", json={"reason": "twice"}, headers=ops)
    assert failed.status_code >= 500
    assert len(runs) == 1
    assert runs[0]["voided"] is True
    assert "ProviderError" in runs[0]["void_reason"]
    assert read["voided"] is True
    for refused in (scored, promoted, recall):
        assert refused.status_code == 409
        assert refused.json()["code"] == "voided"
    assert again.status_code == 200
    assert again.json()["withdrawn"] == []
    assert again.json()["reason"] == runs[0]["void_reason"]  # the first reason stays
    # nothing of the run is left for the reviewer
    assert rows(database_url, "SELECT count(*) FROM review_items WHERE kind = 'l5_bakeoff' "
                "AND state = 'pending'") == [(0,)]  # fmt: skip


def test_ops_can_void_a_run_and_its_items_are_withdrawn(api: TestClient, database_url: str) -> None:
    setup(database_url)
    keyed(database_url)
    with api:
        script(api, two_models)
        locked(api)
        ops = as_user(api, "ops-1")
        run_id = api.post("/v1/l5/bakeoff", json={"scope_id": "MAT.C"}, headers=ops).json()[
            "run_id"
        ]
        first = arm(database_url, A, "reason")
        assert act(api, first, "approve").status_code == 200
        faculty = api.post(f"/v1/l5/bakeoff/{run_id}/void", json={"reason": "broken run"},
                           headers=as_user(api, "faculty-1"))  # fmt: skip
        short = api.post(f"/v1/l5/bakeoff/{run_id}/void", json={"reason": "x"}, headers=ops)
        voided = api.post(f"/v1/l5/bakeoff/{run_id}/void", json={"reason": "broken run"},
                          headers=ops)  # fmt: skip
        missing = api.post("/v1/l5/bakeoff/L5-none/void", json={"reason": "gone"}, headers=ops)
        withdrawn = [item(api, i) for i in voided.json()["withdrawn"]]
    assert faculty.status_code == 403
    assert short.status_code == 422
    assert missing.status_code == 404
    assert voided.status_code == 200
    assert len(withdrawn) == 3  # the one already approved stays as decided
    assert {w["state"] for w in withdrawn} == {"rejected"}
    assert rows(database_url, "SELECT DISTINCT actor, reason_code, reason FROM review_actions "
                "WHERE item_id = ANY(%s::uuid[])", voided.json()["withdrawn"]) == [
        ("ops-1", "other", f"bake-off {run_id} voided: broken run")
    ]  # fmt: skip
    assert rows(database_url, "SELECT voided_by, void_reason FROM eval.l5_bakeoff_runs "
                "WHERE run_id = %s", run_id) == [("ops-1", "broken run")]  # fmt: skip
