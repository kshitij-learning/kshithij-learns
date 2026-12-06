"""B13's answer key: the join rules on their own, then over HTTP on a real database with the
4 April Shift 2 layout. The key is hand-written in NTA's shape (decision D7: no real key yet):
MCQs answered by NTA option id, numeric questions by number."""

from typing import Any

import pytest
from fastapi.testclient import TestClient

from kshitij.papers.keys import LayoutQuestion, labels_of, read_answers
from tests.papers.test_papers_api import as_user, rows
from tests.papers.test_transcription_api import PAPER, act, ready, run

__all__ = ["api"]
from tests.papers.test_papers_api import api

MCQ = LayoutQuestion(1, "q1", "MCQ", ["o1", "o2", "o3", "o4"])
SA = LayoutQuestion(21, "q21", "SA", [])


def entry(qid: str, answer: str) -> dict[str, str]:
    return {"nta_question_id": qid, "answer": answer}


def test_an_mcq_is_keyed_by_option_id_and_a_numeric_question_by_number() -> None:
    answers, report = read_answers([MCQ, SA], [entry("q1", "o3"), entry("q21", " 12.5 ")])
    assert answers == {"q1": "o3", "q21": "12.5"}
    assert (report.matched, report.missing, report.foreign, report.invalid) == ([1, 21], [], [], [])
    assert labels_of(MCQ, "o3") == "C"
    assert labels_of(SA, "12.5") == "12.5"


def test_several_correct_options_after_a_challenge_keep_option_order() -> None:
    answers, _ = read_answers([MCQ], [entry("q1", "o4, o1")])
    assert answers == {"q1": "o1,o4"}
    assert labels_of(MCQ, answers["q1"]) == "A,D"


@pytest.mark.parametrize(
    ("entries", "reason"),
    [
        ([entry("q1", "o9")], "not an option id of this question: o9"),
        ([entry("q1", "B")], "not an option id of this question: B"),  # labels are not ids
        ([entry("q21", "twelve")], "a numeric question's answer must be a number"),
        ([entry("q1", "")], "the answer is empty"),
        ([entry("q1", "o1"), entry("q1", "o2")], "appears 2 times"),
    ],
)
def test_bad_answers_are_reported_never_guessed(entries: list[dict[str, str]], reason: str) -> None:
    answers, report = read_answers([MCQ, SA], entries)
    assert [i["reason"] for i in report.invalid] == [reason]
    assert "q1" not in answers or reason.startswith("a numeric")


def test_missing_foreign_and_dropped_are_named() -> None:
    _, report = read_answers([MCQ, SA], [entry("q999", "o1"), entry("q21", "drop")])
    assert report.missing == [1]
    assert report.foreign == ["q999"]
    assert report.dropped == [21]
    assert report.matched == []


def layout(client: TestClient) -> list[dict[str, Any]]:
    found = client.get(f"/v1/papers/{PAPER}", headers=as_user(client, "ops-1")).json()
    return found["layout"]  # type: ignore[no-any-return]


def full_key(questions: list[dict[str, Any]], pick: int = 1) -> list[dict[str, str]]:
    """Every question answered: the option at index `pick` of each MCQ, the number for SA."""
    return [
        entry(
            q["source_question_id"],
            q["option_ids"][pick] if q["question_type"] == "MCQ" else str(q["number"]),
        )
        for q in questions
    ]


def post_key(client: TestClient, entries: list[dict[str, str]], uid: str = "ops-1") -> Any:
    return client.post(
        f"/v1/papers/{PAPER}/answer-key",
        json={"source": "test key in NTA format", "entries": entries},
        headers=as_user(client, uid),
    )


def test_a_key_joins_now_and_again_when_faculty_approve(api: TestClient, database_url: str) -> None:
    with api:
        ready(api)
        questions = layout(api)
        key = full_key(questions)
        key = [e for e in key if e["nta_question_id"] != questions[2]["source_question_id"]]
        key[2] = entry(questions[3]["source_question_id"], "nope")  # Q4 answered with no option
        key += [entry("123456789", "1")]
        first = post_key(api, key)
        physics = run(api, subjects=["Physics"]).json()["subjects"][0]
        approved = act(api, physics["item_id"], "approve")
        after = api.get(f"/v1/papers/{PAPER}/answer-key", headers=as_user(api, "faculty-1"))

    assert first.status_code == 201, first.text
    report = first.json()
    assert report["version"] == 1
    assert report["missing"] == [3]
    assert report["foreign"] == ["123456789"]
    assert [i["reason"] for i in report["invalid"]] == ["not an option id of this question: nope"]
    assert len(report["matched"]) == 73
    assert report["joined"] == 0  # nothing approved yet
    assert len(report["awaiting"]) == 73
    assert approved.status_code == 200, approved.text
    # approval joined Physics (26-50) as it was written
    assert after.json()["awaiting"] == [n for n in report["matched"] if not 26 <= n <= 50]
    q26 = next(q for q in questions if q["number"] == 26)
    q46 = next(q for q in questions if q["number"] == 46)
    assert rows(
        database_url,
        "SELECT question_id, correct_answer, answer_status, answer_key_version FROM questions "
        "WHERE question_id IN (%s, %s) ORDER BY 1",
        f"{PAPER}_Q026",
        f"{PAPER}_Q046",
    ) == [(f"{PAPER}_Q026", "B", "nta_key", 1), (f"{PAPER}_Q046", "46", "nta_key", 1)]
    assert rows(
        database_url,
        "SELECT source_option_id, is_correct FROM question_options WHERE question_id = %s "
        "ORDER BY position",
        f"{PAPER}_Q026",
    ) == [(o, o == q26["option_ids"][1]) for o in q26["option_ids"]]
    assert q46["question_type"] == "SA"


def test_a_revised_key_is_a_new_version_and_reports_what_changed(
    api: TestClient, database_url: str
) -> None:
    with api:
        ready(api)
        questions = layout(api)
        physics = run(api, subjects=["Physics"]).json()["subjects"][0]
        act(api, physics["item_id"], "approve")
        first = post_key(api, full_key(questions))
        again = post_key(api, full_key(questions))
        revised = full_key(questions)
        q27 = next(q for q in questions if q["number"] == 27)
        revised[26] = entry(q27["source_question_id"], q27["option_ids"][3])
        revised[27] = entry(revised[27]["nta_question_id"], "DROP")
        second = post_key(api, revised)

    assert first.json()["joined"] == 25
    assert again.status_code == 409
    assert again.json()["code"] == "same_key"
    body = second.json()
    assert body["version"] == 2
    assert body["dropped"] == [28]
    assert body["changed"] == [
        {"number": 27, "before": q27["option_ids"][1], "after": q27["option_ids"][3]},
        {"number": 28, "before": revised_before(questions, 28), "after": "DROP"},
    ]
    assert rows(
        database_url,
        "SELECT order_in_paper, correct_answer, answer_status, answer_key_version "
        "FROM questions WHERE order_in_paper IN (27, 28) ORDER BY 1",
    ) == [(27, "D", "nta_key", 2), (28, None, "pending", None)]
    assert rows(
        database_url,
        "SELECT count(*) FILTER (WHERE is_correct IS NULL) FROM question_options o "
        "JOIN questions q USING (question_id) WHERE q.order_in_paper = 28",
    ) == [(4,)]


def revised_before(questions: list[dict[str, Any]], number: int) -> str:
    q = next(q for q in questions if q["number"] == number)
    return str(q["option_ids"][1])


def test_roles_states_and_unknowns(api: TestClient) -> None:
    with api:
        early = post_key(api, [entry("x", "1")])  # no such paper yet
        ready(api)
        none_yet = api.get(f"/v1/papers/{PAPER}/answer-key", headers=as_user(api, "ops-1"))
        faculty = post_key(api, full_key(layout(api)), uid="faculty-1")
        empty = post_key(api, [])
        student = api.get(f"/v1/papers/{PAPER}/answer-key", headers=as_user(api, "student-1"))

    assert early.status_code == 404
    assert none_yet.status_code == 404
    assert none_yet.json()["code"] == "no_key"
    assert faculty.status_code == 403
    assert empty.status_code == 422
    assert student.status_code == 403
