"""B24 and B25 over HTTP on a real database, on the fake model: L6+7 and L8 after L5, every
L8 key solved independently before staging, the L1 back-links, option matching, then a draft
release compiled from approved records only and published by one review."""

import dataclasses
import json
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from kshitij.content.cards import parse_card
from kshitij.llm.fake import canned, layer_l8
from kshitij.llm.types import ProviderRequest, ProviderResponse
from tests.layers.test_l1_api import A, B
from tests.layers.test_l2_l4_api import approve_all, generate, prompts, setup
from tests.layers.test_l5_bakeoff_api import keyed, locked
from tests.papers.test_papers_api import api, as_user, rows
from tests.papers.test_transcription_api import act, item, script

__all__ = ["api"]
VERSION = "mat-c-v1"


def more_questions(database_url: str) -> None:
    """Q1 gets two more wrong options (a slip, and one nothing explains); Q4 is a keyed
    numeric question on A."""
    with psycopg.connect(database_url, autocommit=True) as conn:
        for label, text in (("C", "$x > 3$"), ("D", "$x < 2$")):
            conn.execute(
                "INSERT INTO question_options (question_id, option_label, option_text, "
                "is_correct) VALUES ('Q1', %s, %s, false)",
                (label, text),
            )
        conn.execute(
            "INSERT INTO questions (question_id, exam_type, subject, question_text, "
            "question_type, correct_answer, order_in_paper, section, primary_concept_id, "
            "status, answer_status) VALUES ('Q4', 'jee_mains', 'Mathematics', 'How many "
            "integers are in the domain?', 'numeric', '3', 3, 'Section B', %s, 'approved', "
            "'nta_key')",
            (A,),
        )


def through_l5(client: TestClient) -> None:
    locked(client)
    approve_all(client, generate(client, "L5"))


def post(client: TestClient, path: str, body: dict[str, Any]) -> Any:
    return client.post(path, json=body, headers=as_user(client, "ops-1"))


def test_cards_are_built_checked_reviewed_compiled_and_released(
    api: TestClient, database_url: str
) -> None:
    setup(database_url)
    keyed(database_url)
    more_questions(database_url)
    with api:
        requests = script(api, canned)
        through_l4_only = api.post("/v1/layers/L6/generate", json={"scope_id": "MAT.C"},
                                   headers=as_user(api, "ops-1"))  # fmt: skip
        through_l5(api)
        l6 = generate(api, "L6")
        approve_all(api, l6)
        l8 = generate(api, "L8")
        l8_draft = item(api, str(l8[A]["item_id"]))["draft"]
        approve_all(api, l8)
        l1b = generate(api, "L1B")
        approve_all(api, l1b)
        early = post(api, "/v1/content/compile", {"scope_id": "MAT.C", "version_id": VERSION})
        matched = post(api, "/v1/content/match", {"scope_id": "MAT.C"}).json()
        q1 = next(q for q in matched["questions"] if q["question_id"] == "Q1")
        approved_match = act(api, str(q1["item_id"]), "approve")
        compiled = post(api, "/v1/content/compile", {"scope_id": "MAT.C", "version_id": VERSION})
        released = act(api, compiled.json()["item_id"], "approve")
        frozen = post(api, "/v1/content/compile", {"scope_id": "MAT.C", "version_id": VERSION})
        report = api.get("/v1/content/key-checks?scope_id=MAT.C",
                         headers=as_user(api, "faculty-1")).json()  # fmt: skip
        record = api.get(f"/v1/layers/L1B/{A}", headers=as_user(api, "faculty-1")).json()
        cards = rows(database_url, "SELECT card_id::text, card_type, option_id FROM "
                     "diagnostic_cards WHERE content_version = %s", VERSION)  # fmt: skip
        chains = {
            c[1] + ("" if c[2] is not None else "/numeric"): api.get(
                f"/v1/decisions/explain?entity=diagnostic_cards:{c[0]}",
                headers=as_user(api, "faculty-1"),
            ).json()
            for c in cards
        }

    # L6+7 needs L5 approved; then one template per eligible pair, each with defaults
    assert through_l4_only.status_code == 409 or all(
        c["status"] == "blocked" for c in through_l4_only.json()["concepts"]
    )
    assert l6[A]["status"] == "staged"
    l6_prompt = next(p for p in prompts(requests, "L6") if f"Concept: {A}" in p)
    assert "PAIR: MIS." in l6_prompt
    templates = rows(database_url, "SELECT template_id, misconception_id, param_defaults FROM "
                     "distractor_templates WHERE concept_id = %s ORDER BY position", A)  # fmt: skip
    assert templates
    assert templates[0][0] == f"DT.{A}.01"
    assert all(t[2] for t in templates)
    sources = rows(database_url, "SELECT wrong_option_sources FROM question_type_templates "
                   "WHERE concept_id = %s", A)  # fmt: skip
    assert any(s[0]["distractor_templates"] for s in sources)
    # L8: one probe per misconception, both keys solved before staging, with code execution
    verify = [r for r in requests if "[[layer_l8_verify]]" in r.prompt]
    # A and B, one solve for both parts of each probe. The scripted probes are all alike, so a
    # solve that starts after another has finished reuses its answer: count solves, not calls.
    solved = rows(database_url, "SELECT count(*) FROM llm_calls WHERE task = 'layer_l8_verify' "
                  "AND status IN ('ok', 'cache_hit')")  # fmt: skip
    assert solved == [(2 * len(l8_draft["probes"]),)]
    assert verify
    assert all(r.builtin_tools == ("code_execution",) for r in verify)
    assert "compare it with this stated answer: 3" in verify[0].prompt
    checks = rows(database_url, "SELECT part, agrees FROM probe_key_checks ORDER BY position, part")
    assert {c[1] for c in checks} == {True}
    assert report["diagnostic"]["checked"] == report["diagnostic"]["agreed"] > 0
    probes = rows(database_url, "SELECT misconception_label, key_check->>'faculty_changed' "
                  "FROM diagnostic_probes WHERE NOT fixture")  # fmt: skip
    assert probes
    assert all(p == ("B", "false") for p in probes)
    # back-links land on the factsheet's steps
    assert record["record"]["branches"][0]["misconception_ids"]
    # compile refuses until every wrong option of Q1 is matched... it leaves Q1 out
    assert early.status_code == 200
    assert early.json()["summary"]["left_out_unmatched"] == ["Q1"]
    # matching: one item per keyed MCQ; the pending-key question is never matched
    assert [q["question_id"] for q in matched["questions"]] == ["Q1"]
    assert approved_match.status_code == 200, approved_match.text
    kinds = rows(database_url, "SELECT o.option_label, d.kind, d.misconception_id FROM "
                 "option_diagnoses d JOIN question_options o USING (option_id) "
                 "ORDER BY 1")  # fmt: skip
    assert [(k[0], k[1]) for k in kinds] == [
        ("A", "misconception"),
        ("C", "execution_slip"),
        ("D", "unmapped"),
    ]
    assert rows(database_url, "SELECT misconception_id FROM question_options WHERE "
                "question_id = 'Q1' AND option_label = 'A'") == [(kinds[0][2],)]  # fmt: skip
    # compile: three option cards and a numeric fallback, all valid; release publishes
    assert compiled.status_code == 200, compiled.text
    summary = compiled.json()["summary"]
    assert summary["by_type"] == {"misconception": 1, "execution_slip": 1, "concept_fallback": 2}
    assert summary["left_out_unmatched"] == []
    ideas = rows(database_url, "SELECT correct_conception FROM misconceptions")
    fixes = rows(database_url, "SELECT misconception_id, remediation FROM misconceptions")
    probe_keys = rows(
        database_url, "SELECT probe_id, options, correct_label FROM diagnostic_probes"
    )
    keyed_probes = {r[0]: r[1:] for r in probe_keys}
    for (card,) in rows(database_url, "SELECT card FROM diagnostic_cards WHERE "
                        "content_version = %s", VERSION):  # fmt: skip
        parse_card(card)
        # every card says when its source was approved; a fallback, when L1 was (v0.49)
        assert card["provenance"]["approved_at"], card["card_type"]
        # B48: a fallback card tells students the approved correct ideas, and a probe's key
        # still names the option faculty approved as right
        for m in card.get("top_misconceptions", []):
            assert (m["correct_idea"],) in ideas
        if card["card_type"] == "misconception":
            assert (card["misconception_id"], card["how_to_fix"]) in fixes
        if card.get("probe"):
            given, key = keyed_probes[card["probe"]["probe_id"]]
            right = {o["label"]: o["text"] for o in card["probe"]["options"]}
            assert right[card["probe"]["correct_label"]] == next(
                o["text"] for o in given if o["label"] == key
            )
    assert released.status_code == 200, released.text
    assert rows(database_url, "SELECT state FROM content_versions WHERE version_id = %s",
                VERSION) == [("published",)]  # fmt: skip
    assert rows(database_url, "SELECT question_id, status FROM questions WHERE question_id IN "
                "('Q1', 'Q3', 'Q4') ORDER BY 1") == [
        ("Q1", "published"), ("Q3", "approved"), ("Q4", "published")
    ]  # fmt: skip
    published = rows(database_url, "SELECT concept_id FROM concept_nodes WHERE status = "
                     "'published' ORDER BY 1")  # fmt: skip
    assert [p[0] for p in published] == ["MAT.C", "MAT.C.T", A]
    assert frozen.status_code == 409
    # each card's sources are in the decision log (v0.48): explain from a card reaches the
    # match, L1, L1B, L5, L6+7, L8 and its key check, and the release, with their calls
    compiled_ids = {c[0] for c in cards}
    logged = rows(database_url, "SELECT entity_id, inputs_ref FROM decision_log WHERE "
                  "kind = 'card_compile'")  # fmt: skip
    assert compiled_ids <= {r[0] for r in logged}
    # the early compile's cards keep their decisions after the draft is rebuilt; the refused
    # (frozen) compile logs none
    assert len(logged) == len(cards) + early.json()["summary"]["cards"]
    reached = {k: {f"{e['entity_type']}:{e['entity_id']}" for e in v["entities"]}
               for k, v in chains.items()}  # fmt: skip
    probe = rows(database_url, "SELECT position FROM diagnostic_probes p JOIN diagnostic_cards "
                 "c USING (probe_id) WHERE c.card_type = 'misconception'")[0][0]  # fmt: skip
    assert {
        "questions:Q1", f"misconceptions:{A}", f"distractor_templates:{A}",
        f"diagnostic_probes:{A}", f"diagnostic_probes:{A}#{probe}",
        f"content_versions:{VERSION}",
    } < reached["misconception"]  # fmt: skip
    assert reached["execution_slip"] >= {"questions:Q1", f"content_versions:{VERSION}"}
    assert {f"concept_factsheet:{A}", f"concept_factsheets:{A}", f"misconceptions:{A}",
            f"content_versions:{VERSION}"} < reached["concept_fallback/numeric"]  # fmt: skip
    assert "questions:Q1" in reached["concept_fallback"]
    assert "questions:Q4" not in reached["concept_fallback/numeric"]
    mis = chains["misconception"]
    costs = {f"{e['entity_type']}:{e['entity_id']}": e for e in mis["entities"]}
    for ref in ("questions:Q1", f"misconceptions:{A}", f"distractor_templates:{A}",
                f"diagnostic_probes:{A}", f"diagnostic_probes:{A}#{probe}"):  # fmt: skip
        assert costs[ref]["calls"] > 0, ref
    assert float(mis["cost_usd"]) == pytest.approx(
        sum(float(e["cost_usd"]) for e in mis["entities"])
    )
    steps = {(d["depth"], d["decision"]["kind"]) for d in mis["decisions"]}
    assert (0, "card_compile") in steps
    assert {(1, "review")} <= steps  # the faculty approvals of what the card rests on
    assert B  # B has no questions: it gets no card and stays unpublished


def wrong_key(request: ProviderRequest) -> ProviderResponse:
    """The solver says the first probe's key is C, not A."""
    out = canned(request)
    if "[[layer_l8_verify]]" in request.prompt:
        data = json.loads(out.text)
        data["diagnostic_label"] = "C"
        return dataclasses.replace(out, text=json.dumps(data))
    return out


def test_a_disputed_key_is_flagged_and_cannot_be_approved_unchanged(
    api: TestClient, database_url: str
) -> None:
    setup(database_url)
    keyed(database_url)
    with api:
        script(api, canned)
        through_l5(api)
        script(api, wrong_key)
        l8 = generate(api, "L8")
        item_id = str(l8[A]["item_id"])
        draft = item(api, item_id)["draft"]
        unchanged = act(api, item_id, "approve")
        fixed = [{**p, "correct_label": "C", "misconception_label": "B"} for p in draft["probes"]]
        edited = act(api, item_id, "edit", payload={**draft, "probes": fixed})
        report = api.get("/v1/content/key-checks?scope_id=MAT.C",
                         headers=as_user(api, "faculty-1")).json()  # fmt: skip
        script(api, canned)
        approve_all(api, generate(api, "L6"))
        fewer = generate(api, "L5", regenerate=True)
        l5_item = str(fewer[A]["item_id"])
        l5_draft = item(api, l5_item)["draft"]
        dropped = act(api, l5_item, "edit", payload={
            **l5_draft, "misconceptions": l5_draft["misconceptions"][:1]})  # fmt: skip

    assert "key_mismatch" in [f["code"] for f in l8[A]["flags"]]
    assert unchanged.status_code == 422
    assert "key" in unchanged.text
    assert edited.status_code == 200, edited.text
    assert report["diagnostic"]["disagreed"] > 0
    assert report["diagnostic"]["faculty_changed_or_rejected"] > 0
    assert rows(database_url, "SELECT DISTINCT correct_label FROM diagnostic_probes "
                "WHERE NOT fixture") == [("C",)]  # fmt: skip
    # L5 cannot drop a misconception that later layers use
    assert dropped.status_code == 422
    assert "rebuild the later layers first" in dropped.text


def test_a_disputed_key_is_repaired_before_staging(api: TestClient, database_url: str) -> None:
    """v0.42: the solve runs inside the build loop, so a disagreement is repaired like a broken
    rule; the staged item carries no dispute and the final probes are not solved twice."""
    setup(database_url)
    keyed(database_url)
    seen: list[str] = []

    def wrong_until_repaired(request: ProviderRequest) -> ProviderResponse:
        """The first draft's keys are disputed; the repair writes the keys the solver gets."""
        seen.append(request.prompt.split("]]", 1)[0])
        if request.prompt.startswith("[[build_repair]]"):
            text = layer_l8(request)  # the corrected probes
            return ProviderResponse(text, "STOP", 1, 0, 1, 0)
        out = canned(request)
        if request.prompt.startswith("[[layer_l8]]"):  # the first draft, marked
            return dataclasses.replace(out, text=out.text.replace("For which", "First: for which"))
        if "[[layer_l8_verify]]" in request.prompt and "First: for which" in request.prompt:
            data = json.loads(out.text)
            data["diagnostic_label"] = "C"
            return dataclasses.replace(out, text=json.dumps(data))
        return out

    with api:
        script(api, canned)
        through_l5(api)
        requests = script(api, wrong_until_repaired)
        l8 = generate(api, "L8")
    tiers = [r.model for r in requests if r.prompt.startswith("[[layer_l8]]")]
    assert {c["status"] for c in l8.values()} == {"staged"}, [c["reason"] for c in l8.values()]
    assert not [f for c in l8.values() for f in c["flags"] if "key" in f["code"]]
    assert seen.count("[[build_repair") == 2  # one repair per concept, no escalation
    assert seen.count("[[layer_l8") == 2
    assert tiers
    assert all("flash-lite" not in m for m in tiers)  # L8 writes on the reason tier (v0.42)
    # Only the staged payload's checks are kept, once each, and they agree.
    kept = rows(database_url, "SELECT item_id, position, part, agrees FROM probe_key_checks")
    assert kept
    assert all(r[3] for r in kept)
    assert len(kept) == len(set(kept))


def test_a_fresh_rerun_calls_the_model_again(api: TestClient, database_url: str) -> None:
    """v0.42: after a rejection, a plain re-run replays the cached answers; `fresh` does not."""
    setup(database_url)
    keyed(database_url)
    with api:
        script(api, canned)
        through_l5(api)
        first = generate(api, "L8")
        for c in first.values():
            act(api, str(c["item_id"]), "reject", reason="wrong keys", reason_code="other")
        replayed = generate(api, "L8")
        for c in replayed.values():
            act(api, str(c["item_id"]), "reject", reason="wrong keys", reason_code="other")
        fresh = generate(api, "L8", fresh=True)

    assert all(c["cost_usd"] == "0" for c in replayed.values())
    assert all(c["cost_usd"] != "0" for c in fresh.values())
    assert {c["status"] for c in fresh.values()} == {"staged"}


def bad_match(request: ProviderRequest) -> ProviderResponse:
    """Every option-match answer names a misconception the concept does not have."""
    out = canned(request)
    if "[[option_match]]" in request.prompt:
        data = json.loads(out.text)
        for option in data["options"]:
            if option["kind"] == "misconception":
                option["misconception_id"] = "MIS.NOT.THERE"
        return dataclasses.replace(out, text=json.dumps(data))
    return out


def matched_q1(client: TestClient, **body: Any) -> Any:
    return post(client, "/v1/content/match", {"scope_id": "MAT.C", **body})


def test_a_fresh_rematch_calls_the_model_again_and_a_budget_stop_is_402(
    api: TestClient, database_url: str
) -> None:
    """After a rejected match, a plain re-match replays the cached answer and `fresh` calls
    the model; a run cap too small for one call fails with 402, not 500 (v0.49)."""
    setup(database_url)
    keyed(database_url)
    with api:
        script(api, canned)
        through_l5(api)
        approve_all(api, generate(api, "L6"))
        script(api, bad_match)  # the first answer breaks a rule, so the loop calls again
        capped = matched_q1(api, run_cap_usd="0.000001")
        script(api, canned)
        first = matched_q1(api).json()["questions"][0]
        act(api, str(first["item_id"]), "reject", reason="wrong match", reason_code="other")
        replayed = matched_q1(api).json()["questions"][0]
        act(api, str(replayed["item_id"]), "reject", reason="wrong match", reason_code="other")
        fresh = matched_q1(api, fresh=True).json()["questions"][0]

    assert capped.status_code == 402, capped.text
    assert capped.json()["code"] == "budget_exceeded"
    assert first["cost_usd"] != "0"
    assert replayed["cost_usd"] == "0"
    assert (fresh["status"], fresh["question_id"]) == ("staged", "Q1")
    assert fresh["cost_usd"] != "0"


def test_an_approved_l5_is_revised_in_place_without_a_model_call(
    api: TestClient, database_url: str
) -> None:
    """v0.50: ops stage the approved L5 again, unchanged; faculty correct its text; approval
    rewrites it and keeps every id, so L6+7, L8 and matched options still point at it."""
    setup(database_url)
    keyed(database_url)
    with api:
        requests = script(api, canned)
        ops = as_user(api, "ops-1")
        nothing = api.post(f"/v1/layers/L5/{A}/revise", headers=ops)
        through_l5(api)
        approve_all(api, generate(api, "L6"))
        before = rows(database_url, "SELECT misconception_id, remediation FROM misconceptions "
                      "WHERE NOT fixture ORDER BY 1")  # fmt: skip
        calls = len(requests)
        revised = api.post(f"/v1/layers/L5/{A}/revise", headers=ops)
        twice = api.post(f"/v1/layers/L5/{A}/revise", headers=ops)
        other = api.post(f"/v1/layers/L6/{A}/revise", headers=ops)
        not_ops = api.post(f"/v1/layers/L5/{A}/revise", headers=as_user(api, "faculty-1"))
        staged = revised.json()["concepts"][0]
        draft = item(api, str(staged["item_id"]))["draft"]
        fixed = "Start from the vertex form and check which axis the parabola opens along."
        edited = act(api, str(staged["item_id"]), "edit", payload={**draft, "misconceptions": [
            {**draft["misconceptions"][0], "remediation": fixed}, *draft["misconceptions"][1:]
        ]})  # fmt: skip

    assert nothing.status_code == 409
    assert nothing.json()["code"] == "not_approved"
    assert revised.status_code == 200, revised.text
    assert (staged["status"], staged["cost_usd"]) == ("staged", "0")
    assert [f["code"] for f in staged["flags"]] == ["revise"]
    assert len(requests) == calls  # no model call
    # the draft is the approved record as it is, in the layer's own shape
    assert [m["remediation"] for m in draft["misconceptions"]] == [
        r[1] for r in before if r[0].startswith(f"MIS.{A}.")
    ]
    assert "misconception_id" not in draft["misconceptions"][0]
    assert twice.status_code == 409
    assert twice.json()["code"] == "pending"
    assert other.status_code == 422
    assert other.json()["code"] == "not_revisable"
    assert not_ops.status_code == 403
    assert edited.status_code == 200, edited.text
    after = rows(database_url, "SELECT misconception_id, remediation FROM misconceptions "
                 "WHERE NOT fixture ORDER BY 1")  # fmt: skip
    assert [r[0] for r in after] == [r[0] for r in before]  # every id kept
    assert after[0][1] == fixed
    assert after[1:] == before[1:]
    used = rows(database_url, "SELECT count(*) FROM distractor_templates d JOIN misconceptions "
                "m USING (misconception_id) WHERE NOT m.fixture")  # fmt: skip
    assert used[0][0] > 0  # L6+7 still points at the revised misconceptions


def test_an_approved_match_is_corrected_without_a_model_call(
    api: TestClient, database_url: str
) -> None:
    """A match approved with broken math (before the check) stops a compile, goes back to review
    as it is, cannot be approved unchanged, and compiles once its text is corrected."""
    setup(database_url)
    keyed(database_url)
    more_questions(database_url)
    path = "/v1/content/match/Q1/revise"
    release = {"scope_id": "MAT.C", "version_id": VERSION}
    with api:
        requests = script(api, canned)
        ops = as_user(api, "ops-1")
        through_l5(api)
        for layer in ("L6", "L8"):
            approve_all(api, generate(api, layer))
        nothing = api.post(path, headers=ops)
        first = matched_q1(api).json()["questions"][0]
        assert act(api, str(first["item_id"]), "approve").status_code == 200
        with psycopg.connect(database_url, autocommit=True) as conn:
            conn.execute("UPDATE option_diagnoses SET correct_step = %s WHERE kind = "
                         "'execution_slip'", ("$2 \times 3$",))  # fmt: skip
            conn.execute("UPDATE review_items SET final = jsonb_set(final, "
                         "'{options,1,correct_step}', to_jsonb(%s::text)) WHERE item_id = %s",
                         ("$2 \times 3$", first["item_id"]))  # fmt: skip
        refused = post(api, "/v1/content/compile", release)
        calls = len(requests)
        revised = api.post(path, headers=ops)
        twice = api.post(path, headers=ops)
        unknown = api.post("/v1/content/match/NOPE/revise", headers=ops)
        not_ops = api.post(path, headers=as_user(api, "faculty-1"))
        staged = str(revised.json()["item_id"])
        draft = item(api, staged)["draft"]
        unchanged = act(api, staged, "approve")
        options = [dict(o) for o in draft["options"]]
        options[1]["correct_step"] = r"$2 \times 3$"
        edited = act(api, staged, "edit", payload={**draft, "options": options})
        after = len(requests)
        compiled = post(api, "/v1/content/compile", release)

    assert (nothing.status_code, nothing.json()["code"]) == (409, "not_approved")
    assert (refused.status_code, refused.json()["code"]) == (422, "cards_invalid")
    assert "correct_step holds a broken math command" in refused.text
    assert revised.status_code == 200, revised.text
    assert (revised.json()["status"], revised.json()["cost_usd"]) == ("staged", "0")
    assert after == calls  # no model call
    assert draft["options"][1]["correct_step"] == "$2 \times 3$"
    assert (twice.status_code, twice.json()["code"]) == (409, "pending")
    assert unknown.status_code == 404
    assert not_ops.status_code == 403
    assert unchanged.status_code >= 400
    assert edited.status_code == 200, edited.text
    assert compiled.status_code == 200, compiled.text
    kept = rows(database_url, "SELECT kind, correct_step FROM option_diagnoses JOIN "
                "question_options USING (option_id) ORDER BY option_label")  # fmt: skip
    assert kept == [("misconception", None), ("execution_slip", r"$2 \times 3$"),
                    ("unmapped", None)]  # fmt: skip
