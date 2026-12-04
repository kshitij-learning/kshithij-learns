"""The chapter test (B30 decision 3), database-enforced isolation (decision 1) and coverage
(decision 4), in a real database."""

import asyncio
from uuid import UUID

import psycopg
import pytest
from psycopg_pool import AsyncConnectionPool

from kshitij.content import fixture
from kshitij.kernel.db import runtime_transaction
from tests.practice.conftest import CHAPTER, VERSION, Answer, World, build, option_for


def start(world: World, uid: str = "student-a", **body: object) -> dict[str, object]:
    reply = world.client.post(
        "/v1/chapter-tests", json={"chapter_id": CHAPTER, **body}, headers=world.auth(uid)
    )
    assert reply.status_code == 201, reply.json()
    return reply.json()  # type: ignore[no-any-return]


def test_a_chapter_test_withholds_marks_until_it_is_finished(world: World, answer: Answer) -> None:
    test = start(world, size=4)
    test_id = test["test_id"]
    questions = [q["question"] for q in test["questions"]]  # type: ignore[attr-defined]
    assert (len(questions), test["result"], test["content_version"]) == (4, None, VERSION)

    replies = []
    for q in questions[:3]:
        body = (
            {"numeric_answer": "0"}
            if q["question_type"] == "numeric"
            else {"option_label": option_for(world, None, q["question_id"])[1]}
        )
        replies.append(answer(question_id=q["question_id"], chapter_test_id=test_id, **body))
    first = replies[0].json()
    assert {(r.status_code, r.json()["is_correct"], r.json()["card"]) for r in replies} == {
        (201, None, None)
    }
    hidden = world.client.get(f"/v1/reports/{first['answer_id']}", headers=world.auth("student-a"))
    assert (hidden.status_code, hidden.json()["code"]) == (409, "test_not_finished")

    again = answer(
        question_id=questions[0]["question_id"],
        chapter_test_id=test_id,
        **(
            {"numeric_answer": "1"}
            if questions[0]["question_type"] == "numeric"
            else {"option_label": "A"}
        ),
    )
    assert (again.status_code, again.json()["code"]) == (409, "already_answered")
    outside = next(
        qid
        for (qid,) in world.rows("SELECT question_id FROM questions ORDER BY 1")
        if qid not in {q["question_id"] for q in questions}
    )
    stray = answer(question_id=outside, chapter_test_id=test_id, option_label="A")
    assert (stray.status_code, stray.json()["code"]) == (422, "not_in_test")

    finished = world.client.post(
        f"/v1/chapter-tests/{test_id}/finish", headers=world.auth("student-a")
    )
    twice = world.client.post(
        f"/v1/chapter-tests/{test_id}/finish", headers=world.auth("student-a")
    )
    assert finished.status_code == 200
    result = finished.json()
    assert twice.json() == result
    assert result["result"]["total"] == 4
    assert result["result"]["answered"] == 3
    marked = {a["question_id"]: a for a in result["answers"]}
    expected_right = sum(1 for q in questions[:3] if q["question_type"] == "MCQ")
    assert result["result"]["correct"] == expected_right
    assert all(a["is_correct"] is not None and a["correct_answer"] for a in marked.values())
    assert all((a["card"] is None) == a["is_correct"] for a in marked.values())
    assert [q["answered"] for q in result["questions"]] == [True, True, True, False]

    late = answer(
        question_id=questions[3]["question_id"], chapter_test_id=test_id, option_label="A"
    )
    assert (late.status_code, late.json()["code"]) == (409, "test_finished")
    shown = world.client.get(f"/v1/reports/{first['answer_id']}", headers=world.auth("student-a"))
    assert shown.json() == marked[first["question_id"]]


def test_a_test_draws_only_covered_questions_under_its_chapter(world: World) -> None:
    full = start(world, size=30)
    assert len(full["questions"]) == 10  # type: ignore[arg-type]
    # A version in which one wrong option of FIX_Q01 has no card leaves FIX_Q01 out.
    partial = "fixture-partial"
    with psycopg.connect(world.url, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO content_versions (version_id, label, fixture, created_by) "
            "VALUES (%s, 'partial', true, 't')",
            (partial,),
        )
        conn.execute(
            "INSERT INTO diagnostic_cards (content_version, question_id, option_id, card_type, "
            "concept_id, misconception_id, probe_id, card) SELECT %s, question_id, option_id, "
            "card_type, concept_id, misconception_id, probe_id, card FROM diagnostic_cards c "
            "WHERE content_version = %s AND NOT (question_id = 'FIX_Q01' AND option_id = "
            "(SELECT min(option_id) FROM diagnostic_cards WHERE question_id = 'FIX_Q01'))",
            (partial, VERSION),
        )
        conn.execute(
            "UPDATE content_versions SET state = 'published', published_by = 't', "
            "published_at = now() WHERE version_id = %s",
            (partial,),
        )
    with build(world.url, world.keys, content_version=partial) as client:
        auth = {**world.auth("student-a"), "Idempotency-Key": "p1"}
        drawn = client.post(
            "/v1/chapter-tests", json={"chapter_id": CHAPTER, "size": 30}, headers=auth
        )
        refused = client.post(
            "/v1/answers", json={"question_id": "FIX_Q01", "option_label": "A"}, headers=auth
        )
    ids = {q["question"]["question_id"] for q in drawn.json()["questions"]}
    assert len(ids) == 9
    assert "FIX_Q01" not in ids
    assert (refused.status_code, refused.json()["code"]) == (404, "not_found")


def test_starting_a_test_is_idempotent_and_needs_covered_questions(world: World) -> None:
    keyed = {**world.auth("student-a"), "Idempotency-Key": "t1"}
    first = world.client.post("/v1/chapter-tests", json={"chapter_id": CHAPTER}, headers=keyed)
    again = world.client.post("/v1/chapter-tests", json={"chapter_id": CHAPTER}, headers=keyed)
    clash = world.client.post(
        "/v1/chapter-tests", json={"chapter_id": CHAPTER, "size": 3}, headers=keyed
    )
    world.rows(
        "INSERT INTO concept_nodes (concept_id, subject, level, name, status) "  # B10: served
        "VALUES ('MAT.EMPTY', 'Mathematics', 2, 'Empty', 'published'), "
        "('MAT.DRAFT', 'Mathematics', 2, 'Draft', 'draft') RETURNING concept_id"
    )
    auth = world.auth("student-a")
    empty = world.client.post("/v1/chapter-tests", json={"chapter_id": "MAT.EMPTY"}, headers=auth)
    unknown = world.client.post("/v1/chapter-tests", json={"chapter_id": "MAT.NONE"}, headers=auth)

    assert first.json()["test_id"] == again.json()["test_id"]
    assert len(first.json()["questions"]) == 10
    assert world.rows("SELECT count(*) FROM chapter_tests") == [(1,)]
    assert clash.status_code == 409
    assert (empty.status_code, empty.json()["code"]) == (422, "no_questions")
    assert unknown.status_code == 404


def test_another_students_test_is_invisible(world: World, answer: Answer) -> None:
    test = start(world)
    path = f"/v1/chapter-tests/{test['test_id']}"
    question_id = test["questions"][0]["question"]["question_id"]  # type: ignore[index]

    assert world.client.get(path, headers=world.auth("student-a")).status_code == 200
    assert world.client.get(path, headers=world.auth("student-b")).status_code == 404
    assert world.client.post(path + "/finish", headers=world.auth("student-b")).status_code == 404
    stolen = answer(
        "student-b", question_id=question_id, chapter_test_id=test["test_id"], option_label="A"
    )
    assert stolen.status_code == 404


def test_the_database_keeps_students_apart(world: World, answer: Answer) -> None:
    """Row-level security under student_api_role, without the API in the way."""
    question_id, label = option_for(world, "misconception")
    answer(question_id=question_id, option_label=label)
    start(world)
    a, b = world.students["student-a"], world.students["student-b"]

    async def as_student(student: UUID, sql: str, *args: object) -> list[tuple[object, ...]]:
        pool = AsyncConnectionPool(world.url, min_size=1, max_size=1, open=False)
        async with pool, runtime_transaction(pool, student) as conn:
            return await (await conn.execute(sql, args)).fetchall()

    counts = (
        "SELECT (SELECT count(*) FROM student_answers), (SELECT count(*) FROM chapter_tests), "
        "(SELECT count(*) FROM chapter_test_questions)"
    )
    assert asyncio.run(as_student(a, counts)) == [(1, 1, 10)]
    assert asyncio.run(as_student(b, counts)) == [(0, 0, 0)]
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        asyncio.run(
            as_student(
                b,
                "INSERT INTO student_answers (student_id, question_id, is_correct) "
                "VALUES (%s, 'FIX_Q01', true)",
                a,
            )
        )
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        asyncio.run(as_student(a, "UPDATE chapter_tests SET chapter_id = 'FIX.MAT'"))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        asyncio.run(as_student(a, "SELECT count(*) FROM misconceptions"))


def test_unloading_the_fixture_removes_tests_and_answers(world: World, answer: Answer) -> None:
    question_id, label = option_for(world, "execution_slip")
    answer(question_id=question_id, option_label=label)
    start(world)

    with psycopg.connect(world.url, autocommit=True) as conn:
        removed = fixture.unload(conn)

    assert (removed["chapter_tests"], removed["student_answers"]) == (1, 1)
    assert world.rows("SELECT count(*) FROM chapter_test_questions") == [(0,)]
