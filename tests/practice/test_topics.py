"""GET /v1/topics (B42 decision 1): what a student can practise, from covered questions only."""

from collections import Counter

import psycopg

from kshitij.practice.topics import tree
from tests.practice.conftest import VERSION, World, build


def test_tree_rolls_counts_up_and_drops_empty_nodes() -> None:
    nodes = {
        "S": ("Maths", 1, None),
        "C2": ("Algebra", 2, "S"),
        "C1": ("Functions", 2, "S"),
        "C1.T": ("Domain", 5, "C1"),
        "C1.U": ("Range", 5, "C1"),
        "LOOP": ("Loop", 5, "LOOP"),
    }
    topics = tree(nodes, Counter({"C1.T": 3, "C1.U": 2, "C2": 1, "GONE": 4}))

    assert [(t.concept_id, t.questions) for t in topics] == [
        ("S", 6),
        ("C2", 1),  # "Algebra" sorts before "Functions"
        ("C1", 5),
        ("C1.T", 3),
        ("C1.U", 2),
    ]
    assert tree(nodes, Counter({"LOOP": 1})) == []  # a self-parent never loops forever


def test_a_student_sees_chapters_and_topics_with_covered_counts(world: World) -> None:
    reply = world.client.get("/v1/topics", headers=world.auth("student-a"))

    assert reply.status_code == 200
    assert reply.headers["x-content-version"] == VERSION
    body = reply.json()
    assert body["content_versions"] == [VERSION]
    assert [(t["concept_id"], t["level"], t["questions"]) for t in body["topics"]] == [
        ("FIX.MAT", 1, 10),
        ("FIX.MAT.FUNC", 2, 10),
        ("FIX.MAT.FUNC.DOMAIN", 5, 10),
    ]  # Log properties and Inequalities hold no questions, so they are not listed
    assert body["topics"][1]["name"] == "Functions"


def test_only_covered_questions_count(world: World) -> None:
    partial = "fixture-partial-topics"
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
        body = client.get("/v1/topics", headers=world.auth("student-a")).json()
    assert {t["concept_id"]: t["questions"] for t in body["topics"]}["FIX.MAT.FUNC"] == 9


def test_topics_are_for_students_with_content(world: World) -> None:
    for uid, code in (("faculty-1", 403), ("no-profile", 403)):
        assert world.client.get("/v1/topics", headers=world.auth(uid)).status_code == code
    assert world.client.get("/v1/topics").status_code == 401
    with build(world.url, world.keys) as client:
        reply = client.get("/v1/topics", headers=world.auth("student-a"))
    assert (reply.status_code, reply.json()["code"]) == (503, "no_content")
