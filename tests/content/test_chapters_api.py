"""B47 over HTTP on a real database, on the fake model: what the Chapters tab is told at each
step of a chapter's build, from no layer to a published release, and that a step shown as
ready is one its route runs."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from kshitij.content.chapters import version_name
from kshitij.llm.fake import canned
from tests.content.test_cards_api import more_questions, post
from tests.layers.test_l1_api import A, B, graph
from tests.layers.test_l2_l4_api import approve_all, generate, setup
from tests.layers.test_l5_bakeoff_api import keyed
from tests.layers.test_l9_vocabulary_api import NEW, after_lock, propose, through_l4
from tests.papers.test_papers_api import api, as_user
from tests.papers.test_transcription_api import act, item, script

__all__ = ["api"]


def read(client: TestClient, uid: str = "faculty-1") -> dict[str, Any]:
    out = client.get("/v1/content/chapters/MAT.C", headers=as_user(client, uid))
    assert out.status_code == 200, out.text
    return dict(out.json())


def states(chapter: dict[str, Any], concept: str) -> dict[str, str]:
    found = next(c for c in chapter["concepts"] if c["concept_id"] == concept)
    return {layer: cell["state"] for layer, cell in found["layers"].items()}


def test_a_chapter_is_followed_from_nothing_to_a_published_release(
    api: TestClient, database_url: str
) -> None:
    setup(database_url)
    keyed(database_url)
    more_questions(database_url)
    with api:
        script(api, canned)
        start = read(api)
        l1 = generate(api, "L1")
        staged = read(api)
        act(api, str(l1[A]["item_id"]), "reject", reason="wrong", reason_code="other")
        approve_all(api, {B: l1[B]})
        rejected = read(api)
        approve_all(api, generate(api, "L1", fresh=True))
        for layer in ("L2", "L3", "L4", "L9"):
            approve_all(api, generate(api, layer))
        unlocked = read(api)
        assert propose(api).status_code == 200
        proposed = read(api)
        assert act(api, proposed["vocabulary"]["item_id"], "approve").status_code == 200
        worded = read(api)
        for layer in ("L5", "L6", "L8", "L1B"):
            approve_all(api, generate(api, layer))
        built = read(api)
        q1 = post(api, "/v1/content/match", {"scope_id": A}).json()["questions"][0]
        matching = read(api)
        assert act(api, q1["item_id"], "approve").status_code == 200
        body = {"scope_id": "MAT.C", "version_id": built["next_version"]}
        compiled = post(api, "/v1/content/compile", body).json()
        drafted = read(api)
        assert act(api, compiled["item_id"], "approve").status_code == 200
        released = read(api)
        listed = api.get("/v1/content/chapters", headers=as_user(api, "ops-1")).json()["chapters"]

    assert (start["name"], start["subject"]) == ("Functions", "Mathematics")
    first = start["concepts"][0]
    assert (first["concept_id"], first["mcq"], first["numeric"], first["awaiting_key"]) == (
        A, 1, 1, 1
    )  # fmt: skip
    assert states(start, A) == {
        "L1": "ready", **dict.fromkeys(("L2", "L3", "L4", "L9", "L5", "L6", "L8", "L1B"), "blocked")
    }  # fmt: skip
    assert start["vocabulary"]["state"] == "blocked"
    assert start["spent"] == {}
    assert start["releases"] == []
    # a staged draft carries its item; a rejected one is ready again, to be run fresh
    cell = staged["concepts"][0]["layers"]["L1"]
    assert (cell["state"], cell["item_id"]) == ("pending", l1[A]["item_id"])
    assert float(staged["spent"]["L1"]) > 0
    cell = rejected["concepts"][0]["layers"]["L1"]
    assert (cell["state"], cell["rejected"], cell["item_id"]) == ("ready", True, None)
    assert states(rejected, B)["L2"] == "ready"
    # L5 waits for the subject's vocabulary as well as for L9
    assert states(unlocked, A)["L9"] == "approved"
    assert states(unlocked, A)["L5"] == "blocked"
    assert unlocked["vocabulary"]["state"] == "ready"
    assert unlocked["vocabulary"]["new_tokens"]
    assert proposed["vocabulary"]["state"] == "pending"
    assert (worded["vocabulary"]["state"], worded["vocabulary"]["new_tokens"]) == ("approved", [])
    assert states(worded, A)["L5"] == "ready"
    # every layer approved, then the keyed MCQ's options, then the release
    assert set(states(built, A).values()) == set(states(built, B).values()) == {"approved"}
    assert [(q["question_id"], q["state"]) for q in built["questions"]] == [("Q1", "ready")]
    assert matching["questions"][0]["state"] == "pending"
    assert matching["questions"][0]["item_id"] == q1["item_id"]
    assert built["next_version"] == "mat-c-v1"
    draft = drafted["releases"][0]
    assert (draft["state"], draft["questions"], draft["cards"]) == ("draft", 2, 4)
    assert (draft["item_id"], draft["left_out"]) == (compiled["item_id"], [])
    assert drafted["next_version"] == "mat-c-v1"  # an open draft is rebuilt, not numbered on
    done = released["releases"][0]
    assert (done["state"], done["published_by"], done["served"]) == (
        "published", "faculty-1", False
    )  # fmt: skip
    assert released["questions"][0]["state"] == "approved"
    assert released["next_version"] == "mat-c-v2"
    assert set(released["spent"]) == {
        "L1", "L2", "L3", "L4", "L9", "vocabulary", "L5", "L6", "L8", "L1B", "match"
    }  # fmt: skip
    assert len(listed) == 1
    assert (listed[0]["questions"], listed[0]["awaiting_key"]) == (2, 1)
    assert (listed[0]["layers_approved"], listed[0]["layers_total"]) == (18, 18)
    assert listed[0]["release"]["version_id"] == "mat-c-v1"


def test_a_later_vocabulary_is_proposed_from_waiting_templates(
    api: TestClient, database_url: str
) -> None:
    """After a lock, new templates wait for the next version; a token merged into another is
    shown as an edit to make, not as a new word to propose again."""
    setup(database_url)
    with api:
        script(api, after_lock)
        through_l4(api)
        approve_all(api, generate(api, "L9"))
        assert act(api, str(propose(api).json()["item_id"]), "approve").status_code == 200
        generate(api, "L9", regenerate=True)
        waiting = read(api)["vocabulary"]
        v2 = str(propose(api).json()["item_id"])
        draft = item(api, v2)["draft"]
        merged = act(api, v2, "edit", payload={
            **draft,
            "additions": [a for a in draft["additions"] if a["token"] == NEW],
            "aliases": [{"from_token": "domain_rule", "to_token": "domain_condition"}],
        })  # fmt: skip
        after = read(api)["vocabulary"]

    assert (waiting["state"], waiting["new_tokens"]) == (
        "ready", ["base_restriction", "domain_rule"]
    )  # fmt: skip
    assert merged.status_code == 200, merged.text
    assert (after["state"], after["new_tokens"]) == ("approved", [])
    assert after["merged"] == [{"token": "domain_rule", "use": "domain_condition"}]


def test_roles_unknown_chapters_and_unlocked_subjects(api: TestClient, database_url: str) -> None:
    graph(database_url, lock=False)
    with api:
        for path in ("/v1/content/chapters", "/v1/content/chapters/MAT.C"):
            assert api.get(path, headers=as_user(api, "student-1")).status_code == 403
        empty = api.get("/v1/content/chapters", headers=as_user(api, "faculty-1"))
        unlocked = api.get("/v1/content/chapters/MAT.C", headers=as_user(api, "faculty-1"))
        unknown = api.get("/v1/content/chapters/MAT.NOPE", headers=as_user(api, "faculty-1"))
    assert empty.json() == {"chapters": []}
    assert (unlocked.status_code, unlocked.json()["code"]) == (409, "not_locked")
    assert unknown.status_code == 404


@pytest.mark.parametrize(
    ("versions", "taken", "name"),
    [
        ([], [], "mat-seq_series-v1"),
        ([{"state": "published", "version_id": "mat-seq_series-v2"}],
         ["mat-seq_series-v2", "mat-seq_series-v10", "mat-conics-v11"], "mat-seq_series-v11"),
        ([{"state": "draft", "version_id": "other"}], ["other"], "other"),
    ],
)  # fmt: skip
def test_the_next_version_is_the_open_draft_or_the_next_number(
    versions: list[dict[str, Any]], taken: list[str], name: str
) -> None:
    assert version_name("MAT.SEQ_SERIES", versions, taken) == name
