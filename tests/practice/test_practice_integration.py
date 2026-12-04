"""Practice and report cards in a real database (B30): every card type, the right-answer path,
numeric marking, no key before marking, practice order, idempotency, headers and errors."""

import json

import pytest

from kshitij.content.cards import parse_card
from tests.practice.conftest import CHAPTER, VERSION, Answer, World, build, option_for


@pytest.mark.parametrize("card_type", ["misconception", "execution_slip", "concept_fallback"])
def test_a_wrong_option_returns_its_card(world: World, answer: Answer, card_type: str) -> None:
    question_id, label = option_for(world, card_type)

    reply = answer(question_id=question_id, option_label=label)

    assert reply.status_code == 201
    body = reply.json()
    assert (body["is_correct"], body["option_label"]) == (False, label)
    stored = world.rows(
        "SELECT c.card, c.card_id FROM diagnostic_cards c "
        "JOIN question_options o USING (option_id) "
        "WHERE o.question_id = %s AND o.option_label = %s",
        question_id,
        label,
    )[0]
    assert body["card"] == parse_card(stored[0]).model_dump(mode="json")
    assert body["card"]["card_type"] == card_type
    assert body["correct_answer"] == option_for(world, None, question_id)[1]
    recorded = world.rows(
        "SELECT card_id, content_version, is_correct, misconception_shown FROM student_answers "
        "WHERE answer_id = %s",
        body["answer_id"],
    )
    assert recorded == [(stored[1], VERSION, False, body["card"].get("misconception_id"))]


def test_the_right_option_returns_no_card(world: World, answer: Answer) -> None:
    question_id, label = option_for(world, None)

    body = answer(question_id=question_id, option_label=label).json()

    assert (body["is_correct"], body["card"], body["correct_answer"]) == (True, None, label)


def test_numeric_answers_compare_as_decimals(world: World, answer: Answer) -> None:
    right = answer(question_id="FIX_Q09", numeric_answer="5.0").json()
    wrong = answer(question_id="FIX_Q09", numeric_answer="4").json()

    assert (right["is_correct"], right["card"]) == (True, None)
    assert wrong["is_correct"] is False
    assert (wrong["card"]["card_type"], wrong["card"]["reason"]) == ("concept_fallback", "numeric")
    assert wrong["correct_answer"] == "5"


def test_the_answer_must_fit_the_question(world: World, answer: Answer) -> None:
    assert answer(question_id="FIX_Q09", option_label="A").json()["code"] == "invalid_answer"
    assert answer(question_id="FIX_Q01", numeric_answer="1").json()["code"] == "invalid_answer"
    both = answer(question_id="FIX_Q01", option_label="A", numeric_answer="1")
    assert (both.status_code, both.json()["code"]) == (422, "invalid_request")
    assert answer(question_id="FIX_Q01", option_label="E").status_code == 422
    assert answer(question_id="FIX_Q01", numeric_answer="1e5").status_code == 422
    missing = answer(question_id="NOPE_Q1", option_label="A")
    assert (missing.status_code, missing.json()["code"]) == (404, "not_found")


def test_a_question_never_carries_its_key(world: World) -> None:
    reply = world.client.get(
        "/v1/practice/next", params={"concept_id": CHAPTER}, headers=world.auth("student-a")
    )

    text = json.dumps(reply.json())
    assert reply.status_code == 200
    assert "correct" not in text
    assert "misconception" not in text
    assert set(reply.json()["question"]) == {
        "question_id",
        "concept_id",
        "question_type",
        "text",
        "options",
    }


def test_practice_serves_unseen_questions_first_then_the_oldest(
    world: World, answer: Answer
) -> None:
    auth = world.auth("student-a")
    seen: list[str] = []
    while True:
        served = world.client.get(
            "/v1/practice/next", params={"concept_id": CHAPTER}, headers=auth
        ).json()
        if served["seen_before"]:
            break
        question = served["question"]
        seen.append(question["question_id"])
        body = (
            {"numeric_answer": "0"}
            if question["question_type"] == "numeric"
            else {"option_label": question["options"][0]["label"]}
        )
        assert answer(question_id=question["question_id"], **body).status_code == 201

    assert len(seen) == len(set(seen)) == served["questions_in_topic"] == 10
    assert served["question"]["question_id"] == seen[0]  # practised longest ago
    # Another student starts from the beginning.
    other = world.client.get(
        "/v1/practice/next", params={"concept_id": CHAPTER}, headers=world.auth("student-b")
    ).json()
    assert (other["seen_before"], other["question"]["question_id"]) == (False, seen[0])


def test_the_report_reads_the_card_back_and_only_for_its_owner(
    world: World, answer: Answer
) -> None:
    question_id, label = option_for(world, "misconception")
    shown = answer(question_id=question_id, option_label=label).json()

    own = world.client.get(f"/v1/reports/{shown['answer_id']}", headers=world.auth("student-a"))
    other = world.client.get(f"/v1/reports/{shown['answer_id']}", headers=world.auth("student-b"))

    assert own.status_code == 200
    assert own.json() == shown
    assert own.headers["X-Content-Version"] == VERSION
    assert (other.status_code, other.json()["code"]) == (404, "not_found")


def test_a_repeated_key_replays_the_answer(world: World, answer: Answer) -> None:
    question_id, label = option_for(world, "execution_slip")

    first = answer(key="same", question_id=question_id, option_label=label)
    again = answer(key="same", question_id=question_id, option_label=label)
    changed = answer(key="same", question_id=question_id, option_label="A")
    unkeyed = world.client.post(
        "/v1/answers",
        json={"question_id": question_id, "option_label": label},
        headers=world.auth("student-a"),
    )

    assert again.json() == first.json()
    assert world.rows("SELECT count(*) FROM student_answers") == [(1,)]
    assert (changed.status_code, changed.json()["code"]) == (409, "idempotency_conflict")
    assert unkeyed.status_code == 422


def test_responses_name_the_content_version_and_the_server_time(
    world: World, answer: Answer
) -> None:
    question_id, label = option_for(world, None)

    reply = answer(question_id=question_id, option_label=label)

    assert reply.headers["X-Content-Version"] == VERSION
    assert reply.headers["Server-Timing"].startswith("app;dur=")
    assert (VERSION, question_id) in world.client.app.state.content._questions  # type: ignore[attr-defined]


def test_who_may_practise(world: World) -> None:
    path, params = "/v1/practice/next", {"concept_id": CHAPTER}

    faculty = world.client.get(path, params=params, headers=world.auth("faculty-1"))
    no_profile = world.client.get(path, params=params, headers=world.auth("no-profile"))
    anonymous = world.client.get(path, params=params)

    assert faculty.status_code == 403
    assert (no_profile.status_code, no_profile.json()["code"]) == (403, "no_student_profile")
    assert anonymous.status_code == 401


def test_topics_without_questions(world: World) -> None:
    world.rows(
        "INSERT INTO concept_nodes (concept_id, subject, level, name, status) "  # B10: served
        "VALUES ('MAT.EMPTY', 'Mathematics', 2, 'Empty', 'published'), "
        "('MAT.DRAFT', 'Mathematics', 2, 'Draft', 'draft') RETURNING concept_id"
    )
    auth = world.auth("student-a")

    unknown = world.client.get("/v1/practice/next", params={"concept_id": "MAT.NONE"}, headers=auth)
    empty = world.client.get("/v1/practice/next", params={"concept_id": "MAT.EMPTY"}, headers=auth)
    draft = world.client.get("/v1/practice/next", params={"concept_id": "MAT.DRAFT"}, headers=auth)

    assert (unknown.status_code, unknown.json()["code"]) == (404, "not_found")
    assert (empty.status_code, empty.json()["code"]) == (404, "no_questions")
    # A graph node faculty have not published is invisible to students (B10, row security).
    assert (draft.status_code, draft.json()["code"]) == (404, "not_found")


def test_nothing_is_served_without_a_pinned_version(world: World) -> None:
    with build(world.url, world.keys) as client:
        reply = client.get(
            "/v1/practice/next", params={"concept_id": CHAPTER}, headers=world.auth("student-a")
        )

    assert (reply.status_code, reply.json()["code"]) == (503, "no_content")


def test_the_span_records_the_card_and_the_cache_hit(world: World) -> None:
    from fastapi.testclient import TestClient
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from kshitij.main import create_app
    from tests.kernel.conftest import make_settings

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    settings = make_settings(world.keys, database_url=world.url, content_version=VERSION)
    question_id, label = option_for(world, "misconception")
    with TestClient(create_app(settings, provider)) as client:
        for key in ("s1", "s2"):
            client.post(
                "/v1/answers",
                json={"question_id": question_id, "option_label": label},
                headers={**world.auth("student-a"), "Idempotency-Key": key},
            )

    servers = [
        s for s in exporter.get_finished_spans() if "kshitij.card_id" in (s.attributes or {})
    ]
    assert [s.attributes["kshitij.content_cache_hit"] for s in servers] == [False, True]  # type: ignore[index]
    assert {s.attributes["kshitij.card_type"] for s in servers} == {"misconception"}  # type: ignore[index]
