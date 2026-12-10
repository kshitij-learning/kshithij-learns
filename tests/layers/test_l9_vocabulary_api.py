"""B22 over HTTP on a real database, on the fake model: L9 core templates after L4, then the
subject's trigger vocabulary proposed from them, locked by faculty approval, and extended by
the next version. A locked version never changes; after the lock, an L9 approval refuses a
token outside it until an addition is locked."""

import dataclasses
import json
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from kshitij.llm.fake import canned
from kshitij.llm.types import ProviderRequest, ProviderResponse
from tests.layers.test_l1_api import A, B
from tests.layers.test_l2_l4_api import approve_all, generate, prompts, setup
from tests.papers.test_papers_api import api, as_user, rows
from tests.papers.test_transcription_api import act, item, script

__all__ = ["api"]
NEW, MERGED = "base_restriction", "log_argument"  # tokens, not secrets


def through_l4(client: TestClient) -> None:
    for layer in ("L1", "L2", "L3", "L4"):
        approve_all(client, generate(client, layer))


def propose(client: TestClient, user: str = "ops-1", scope: str = "MAT.C") -> Any:
    return client.post("/v1/vocabulary/lock", json={"scope_id": scope},
                       headers=as_user(client, user))  # fmt: skip


def test_l9_then_the_vocabulary_is_proposed_and_locked(api: TestClient, database_url: str) -> None:
    setup(database_url)
    with api:
        requests = script(api, canned)
        approve_all(api, generate(api, "L1"))
        early = generate(api, "L9")
        for layer in ("L2", "L3", "L4"):
            approve_all(api, generate(api, layer))
        l9 = generate(api, "L9")
        too_soon = propose(api)
        approve_all(api, l9)
        refused = propose(api, user="faculty-1")
        proposed = propose(api)
        again = propose(api)
        draft = item(api, str(proposed.json()["item_id"]))
        locked = act(api, str(proposed.json()["item_id"]), "approve")
        nothing = propose(api)
        read = api.get("/v1/vocabulary/Mathematics", headers=as_user(api, "faculty-1")).json()
        record = api.get(f"/v1/layers/L9/{A}", headers=as_user(api, "faculty-1")).json()

    # L9 waits for L4; A has a question (flags none), B has none (no_evidence) and is still built
    assert {c["status"] for c in early.values()} == {"blocked"}
    assert early[A]["reason"] == "L4 is not approved"
    assert (l9[A]["status"], l9[B]["status"]) == ("staged", "staged")
    assert [f["code"] for f in l9[B]["flags"]] == ["no_evidence"]
    l9_prompt = next(p for p in prompts(requests, "L9") if f"Concept: {A}" in p)
    assert "- Question shapes:\n  - Find the domain:" in l9_prompt  # built from the L2 shapes
    assert "(not locked yet: name the components in snake_case)" in l9_prompt
    assert rows(
        database_url,
        "SELECT template_id, question_type, jsonb_array_length(parameter_slots), approved_by "
        "FROM question_type_templates WHERE concept_id = %s ORDER BY position",
        A,
    ) == [
        (f"L9.{A}.01", "MCQ", 2, "faculty-1"),
        (f"L9.{A}.02", "MCQ", 2, "faculty-1"),
        (f"L9.{A}.03", "numeric", 2, "faculty-1"),
    ]
    assert record["record"]["templates"][0]["prompt_structure"].startswith("Generate a JEE MCQ")
    # the proposal: refused until every concept has approved templates, ops only, staged once
    assert too_soon.status_code == 409
    assert too_soon.json()["code"] == "l9_not_approved"
    assert refused.status_code == 403
    assert proposed.status_code == 200, proposed.text
    assert proposed.json()["version"] == 1
    assert proposed.json()["new_tokens"] == ["domain_condition", "interval_answer", "log_argument"]
    assert again.json()["status"] == "skipped"
    assert "TOKEN: domain_condition | used by 2 concept(s)" in draft["source_ref"]["text"]
    # approval locks version 1
    assert locked.status_code == 200, locked.text
    assert nothing.status_code == 409
    assert nothing.json()["code"] == "nothing_new"
    assert read["version"] == 1
    assert [t["token"] for t in read["tokens"]] == [
        "domain_condition", "interval_answer", "log_argument"
    ]  # fmt: skip
    assert read["versions"][0]["concepts"] == sorted([A, B])
    assert read["versions"][0]["approved_by"] == "faculty-1"
    with psycopg.connect(database_url, autocommit=True) as conn:
        changes = (
            "UPDATE trigger_vocabulary SET definition = 'x'",
            "DELETE FROM vocabulary_locks",
            "TRUNCATE trigger_vocabulary CASCADE",
        )
        for sql in changes:
            with pytest.raises(psycopg.errors.RaiseException, match="never changes"):
                conn.execute(sql)
        conn.execute("SET ROLE student_api_role")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT count(*) FROM trigger_vocabulary")


def after_lock(request: ProviderRequest) -> ProviderResponse:
    """Once v1 is locked, the model's templates for A use one token outside it."""
    out = canned(request)
    if (
        "[[layer_l9]]" in request.prompt
        and f"Concept: {A}" in request.prompt
        and ("Locked vocabulary v1" in request.prompt)
    ):
        data = json.loads(out.text)
        data["templates"][0]["required_components"] = ["domain_condition", "base_restriction"]
        data["templates"][1]["required_components"] = ["domain_rule"]
        return dataclasses.replace(out, text=json.dumps(data))
    return out


def test_after_the_lock_a_new_token_needs_the_next_version(
    api: TestClient, database_url: str
) -> None:
    setup(database_url)
    with api:
        script(api, after_lock)
        through_l4(api)
        approve_all(api, generate(api, "L9"))
        assert act(api, str(propose(api).json()["item_id"]), "approve").status_code == 200
        rebuilt = generate(api, "L9", regenerate=True)
        a9, b9 = str(rebuilt[A]["item_id"]), str(rebuilt[B]["item_id"])
        refused = act(api, a9, "approve")
        assert act(api, b9, "approve").status_code == 200  # B's tokens are all locked
        v2 = propose(api)
        v2_id = str(v2.json()["item_id"])
        v2_draft = item(api, v2_id)["draft"]
        merged = act(api, v2_id, "edit", payload={
            **v2_draft,
            "additions": [a for a in v2_draft["additions"] if a["token"] == NEW],
            "aliases": [{"from_token": "domain_rule", "to_token": "domain_condition"}],
        })  # fmt: skip
        still = act(api, a9, "approve")
        a9_draft = item(api, a9)["draft"]
        a9_draft["templates"][1]["required_components"] = ["domain_condition"]
        fixed = act(api, a9, "edit", payload=a9_draft)
        read = api.get("/v1/vocabulary/Mathematics", headers=as_user(api, "ops-1")).json()

    # after the lock, the prompt lists the locked tokens, and approval refuses a new one
    assert refused.status_code == 422
    assert "'base_restriction' is not in locked vocabulary v1" in refused.text
    # the next proposal reads the waiting draft's tokens
    assert v2.status_code == 200, v2.text
    assert (v2.json()["version"], v2.json()["new_tokens"]) == (2, ["base_restriction",
                                                                   "domain_rule"])  # fmt: skip
    assert merged.status_code == 200, merged.text
    # version 2 repeats v1 unchanged and adds one token; domain_rule is merged into an old one
    assert read["version"] == 2
    assert [(t["token"], t["added_in"]) for t in read["tokens"]] == [
        ("base_restriction", 2), ("domain_condition", 1), ("interval_answer", 1),
        ("log_argument", 1)
    ]  # fmt: skip
    assert read["versions"][1]["aliases"] == [
        {"from_token": "domain_rule", "to_token": "domain_condition"}
    ]
    assert rows(database_url, "SELECT count(*) FROM trigger_vocabulary") == [(7,)]  # 3 + 4
    # the waiting draft still names domain_rule: faculty edit it to the token it became
    assert still.status_code == 422
    assert "'domain_rule' is not in locked vocabulary v2" in still.text
    assert fixed.status_code == 200, fixed.text
    assert rows(
        database_url,
        "SELECT required_components FROM question_type_templates WHERE template_id = %s",
        f"L9.{A}.01",
    ) == [(["domain_condition", "base_restriction"],)]


def test_aliases_rewrite_the_approved_templates(api: TestClient, database_url: str) -> None:
    setup(database_url)
    with api:
        script(api, canned)
        through_l4(api)
        approve_all(api, generate(api, "L9"))
        v1 = str(propose(api).json()["item_id"])
        draft = item(api, v1)["draft"]
        merged = act(api, v1, "edit", payload={
            **draft,
            "additions": [a for a in draft["additions"] if a["token"] != MERGED],
            "aliases": [{"from_token": "log_argument", "to_token": "domain_condition"}],
        })  # fmt: skip

    assert merged.status_code == 200, merged.text
    assert rows(
        database_url,
        "SELECT required_components FROM question_type_templates WHERE template_id = %s",
        f"L9.{A}.01",
    ) == [(["domain_condition"],)]  # log_argument merged, and not repeated
