"""The gap profile and probes through the API, on the fixture (B31): every event, the
trajectory, the split rules, chapter tests, and isolation enforced by the database."""

from typing import Any

import psycopg

from kshitij.content import fixture
from tests.practice.conftest import Answer, World, option, probe_key, probe_miss, right

DOMAIN = "FIX.MAT.FUNC.DOMAIN"
MIS_01 = "FIX.MIS.FUNC_DOMAIN.01"  # on an option of FIX_Q01; its probe is P1
Q01_MIS = option("FIX_Q01", "misconception", MIS_01)


def gaps(world: World, uid: str = "student-a", **params: Any) -> dict[str, Any]:
    response = world.client.get("/v1/me/gaps", params=params, headers=world.auth(uid))
    assert response.status_code == 200, response.text
    return {g["concept_id"]: g for g in response.json()["gaps"]}


def probe(
    world: World, answer: dict[str, Any], label: str, uid: str = "student-a", key: str = ""
) -> Any:
    probe_id = answer["card"]["probe"]["probe_id"]
    headers = {**world.auth(uid), "Idempotency-Key": key or f"p-{answer['answer_id']}-{label}"}
    return world.client.post(
        f"/v1/probes/{probe_id}/answer",
        json={"answer_id": answer["answer_id"], "option_label": label},
        headers=headers,
    )


LINK = "INSERT INTO misconception_concept_links VALUES (%s, %s)"
UNLINK = "DELETE FROM misconception_concept_links WHERE misconception_id = %s"


def owner(world: World, *statements: tuple[str, tuple[str, ...]]) -> None:
    with psycopg.connect(world.url, autocommit=True) as conn:
        for sql, args in statements:
            conn.execute(sql, args)


def test_the_trajectory_through_the_api(world: World, answer: Answer) -> None:
    wrong = answer(question_id="FIX_Q01", option_label=Q01_MIS).json()
    first = gaps(world)[DOMAIN]
    assert (first["alpha"], first["beta"], first["confirmed"]) == (2.0, 1.0, False)
    assert first["gap_probability"] == 0.6667

    probed = probe(world, wrong, probe_miss(wrong))
    assert probed.status_code == 201, probed.text
    body = probed.json()
    assert (body["is_correct"], body["correct_label"]) == (False, probe_key(wrong))
    moved = body["gaps"][0]
    assert (moved["concept_id"], moved["gap_probability"], moved["confirmed"]) == (
        DOMAIN,
        0.75,
        True,
    )

    for qid in ("FIX_Q02", "FIX_Q03", "FIX_Q04", "FIX_Q05", "FIX_Q06"):
        assert answer(question_id=qid, option_label=right(qid)).json()["is_correct"]
    last = gaps(world, evidence=10)[DOMAIN]
    assert (last["alpha"], last["beta"], last["confirmed"], last["attempts"]) == (
        3.0,
        6.0,
        False,
        7,
    )
    trail = list(reversed(last["evidence"]))
    assert [e["event"] for e in trail] == [
        "misconception", "probe_wrong", *["correct"] * 5,
    ]  # fmt: skip
    assert [e["confirmed_after"] for e in trail] == [False, True, True, True, True, True, False]
    assert trail[1]["probe_answer_id"] == body["probe_answer_id"]
    assert trail[0]["answer_id"] == trail[1]["answer_id"] == wrong["answer_id"]


def test_a_slip_is_recorded_but_moves_nothing_and_a_fallback_moves_half(
    world: World, answer: Answer
) -> None:
    answer(question_id="FIX_Q01", option_label=option("FIX_Q01", "execution_slip"))
    slip = gaps(world)[DOMAIN]
    assert (slip["alpha"], slip["beta"], slip["attempts"]) == (1.0, 1.0, 1)
    assert slip["evidence"][0]["event"] == "execution_slip"

    answer(question_id="FIX_Q02", option_label=option("FIX_Q02", "unmapped"))  # -> fallback
    answer(question_id="FIX_Q09", numeric_answer="4")  # numeric -> concept fallback
    after = gaps(world)[DOMAIN]
    assert (after["alpha"], after["beta"]) == (2.0, 1.0)
    assert [e["event"] for e in after["evidence"][:2]] == ["concept_fallback"] * 2


def test_a_right_probe_moves_towards_no_gap(world: World, answer: Answer) -> None:
    wrong = answer(question_id="FIX_Q01", option_label=Q01_MIS).json()
    body = probe(world, wrong, probe_key(wrong)).json()

    assert (body["is_correct"], body["gaps"][0]["alpha"], body["gaps"][0]["beta"]) == (
        True,
        2.0,
        2.0,
    )
    assert body["gaps"][0]["evidence"][0]["event"] == "probe_right"


def test_a_fallback_card_probe_updates_the_concept_of_its_misconception(
    world: World, answer: Answer
) -> None:
    fallback = answer(question_id="FIX_Q09", numeric_answer="4").json()
    assert fallback["card"]["card_type"] == "concept_fallback"

    body = probe(world, fallback, probe_miss(fallback)).json()
    assert body["is_correct"] is False
    assert [g["concept_id"] for g in body["gaps"]] == [DOMAIN]


def test_probe_answers_are_checked(world: World, answer: Answer) -> None:
    wrong = answer(question_id="FIX_Q01", option_label=Q01_MIS).json()
    correct = answer(question_id="FIX_Q02", option_label=right("FIX_Q02")).json()
    slip = answer(question_id="FIX_Q01", option_label=option("FIX_Q01", "execution_slip")).json()
    url = f"/v1/probes/{wrong['card']['probe']['probe_id']}/answer"

    def post(body: dict[str, Any], uid: str = "student-a", key: str | None = "k") -> Any:
        headers = world.auth(uid) | ({"Idempotency-Key": key} if key else {})
        return world.client.post(url, json=body, headers=headers)

    for other in (correct, slip):  # no card, or a card with no probe
        refused = post(
            {"answer_id": other["answer_id"], "option_label": "A"}, key=f"x{other['answer_id']}"
        )
        assert (refused.status_code, refused.json()["code"]) == (404, "not_found")
    elsewhere = world.client.post(
        "/v1/probes/999999/answer",
        json={"answer_id": wrong["answer_id"], "option_label": "A"},
        headers={**world.auth("student-a"), "Idempotency-Key": "y"},
    )
    assert elsewhere.status_code == 404
    theirs = post({"answer_id": wrong["answer_id"], "option_label": "A"}, uid="student-b")
    assert (theirs.status_code, theirs.json()["code"]) == (404, "not_found")
    assert post({"answer_id": wrong["answer_id"], "option_label": "E"}).status_code == 422
    assert post({"answer_id": wrong["answer_id"], "option_label": "A"}, key=None).status_code == 422

    first = post({"answer_id": wrong["answer_id"], "option_label": "A"}, key="once")
    replay = post({"answer_id": wrong["answer_id"], "option_label": "A"}, key="once")
    assert first.status_code == replay.status_code == 201
    assert first.json() == replay.json()
    again = post({"answer_id": wrong["answer_id"], "option_label": "B"}, key="twice")
    assert (again.status_code, again.json()["code"]) == (409, "already_answered")
    conflict = post({"answer_id": wrong["answer_id"], "option_label": "B"}, key="once")
    assert (conflict.status_code, conflict.json()["code"]) == (409, "idempotency_conflict")
    assert len(world.rows("SELECT 1 FROM probe_answers")) == 1
    assert gaps(world)[DOMAIN]["alpha"] == 3.0  # the replay changed nothing


def test_cross_concept_misconception_splits_half_and_half(world: World, answer: Answer) -> None:
    owner(
        world,
        (LINK, (MIS_01, "FIX.MAT.LOG.PROPS")),
    )
    answer(question_id="FIX_Q01", option_label=Q01_MIS)

    found = gaps(world)
    assert {c: (g["alpha"], g["beta"]) for c, g in found.items()} == {
        DOMAIN: (1.5, 1.0),
        "FIX.MAT.LOG.PROPS": (1.5, 1.0),
    }
    assert found[DOMAIN]["evidence"][0]["weight"] == 0.5


def test_supporting_concept_misconception_leaves_the_primary_clean(
    world: World, answer: Answer
) -> None:
    owner(
        world,
        (UNLINK, (MIS_01,)),
        (LINK, (MIS_01, "FIX.MAT.INEQ")),
    )
    wrong = answer(question_id="FIX_Q01", option_label=Q01_MIS).json()
    probe(world, wrong, probe_miss(wrong))

    found = gaps(world)
    assert list(found) == ["FIX.MAT.INEQ"]
    assert (found["FIX.MAT.INEQ"]["alpha"], found["FIX.MAT.INEQ"]["confirmed"]) == (3.0, True)


def test_a_chapter_test_counts_once_when_it_is_finished(world: World, answer: Answer) -> None:
    started = world.client.post(
        "/v1/chapter-tests",
        json={"chapter_id": "FIX.MAT.FUNC", "size": 30},
        headers=world.auth("student-a"),
    ).json()
    test_id = started["test_id"]
    for q in started["questions"][:3]:
        body = (
            {"numeric_answer": "0"}
            if q["question"]["question_type"] == "numeric"
            else {"option_label": "A"}
        )
        answer(question_id=q["question"]["question_id"], chapter_test_id=test_id, **body)
    assert gaps(world) == {}

    done = world.client.post(f"/v1/chapter-tests/{test_id}/finish", headers=world.auth("student-a"))
    world.client.post(f"/v1/chapter-tests/{test_id}/finish", headers=world.auth("student-a"))
    assert done.status_code == 200
    assert gaps(world)[DOMAIN]["attempts"] == 3
    assert len(world.rows("SELECT 1 FROM gap_evidence")) == 3

    wrong = next((a for a in done.json()["answers"] if a["card"] and a["card"].get("probe")), None)
    if wrong is not None:  # a finished test's card may be probed
        assert probe(world, wrong, "A").status_code == 201


def test_an_open_tests_answer_cannot_be_probed(world: World, answer: Answer) -> None:
    started = world.client.post(
        "/v1/chapter-tests",
        json={"chapter_id": "FIX.MAT.FUNC", "size": 30},
        headers=world.auth("student-a"),
    ).json()
    in_test = answer(
        question_id="FIX_Q01", option_label=Q01_MIS, chapter_test_id=started["test_id"]
    ).json()
    refused = world.client.post(
        "/v1/probes/1/answer",
        json={"answer_id": in_test["answer_id"], "option_label": "A"},
        headers={**world.auth("student-a"), "Idempotency-Key": "open"},
    )
    assert (refused.status_code, refused.json()["code"]) == (409, "test_not_finished")


def test_gaps_are_filtered_ordered_and_private(world: World, answer: Answer) -> None:
    owner(
        world,
        (LINK, (MIS_01, "FIX.MAT.LOG.PROPS")),
    )
    answer(question_id="FIX_Q01", option_label=Q01_MIS)  # both concepts, half each
    answer(question_id="FIX_Q02", option_label=right("FIX_Q02"))  # DOMAIN gets a right answer

    ordered = world.client.get("/v1/me/gaps", headers=world.auth("student-a")).json()["gaps"]
    assert [g["concept_id"] for g in ordered] == ["FIX.MAT.LOG.PROPS", DOMAIN]
    assert ordered[0]["concept_name"]
    only = gaps(world, concept_id=DOMAIN, evidence=0)
    assert list(only) == [DOMAIN]
    assert only[DOMAIN]["evidence"] == []
    assert gaps(world, "student-b") == {}
    assert world.client.get("/v1/me/gaps", headers=world.auth("faculty-1")).status_code == 403
    assert world.client.get("/v1/me/gaps").status_code == 401


def test_the_database_keeps_gap_rows_apart(world: World, answer: Answer) -> None:
    wrong = answer(question_id="FIX_Q01", option_label=Q01_MIS).json()
    probe(world, wrong, probe_miss(wrong))
    a, b = world.students["student-a"], world.students["student-b"]

    def as_student(sid: object, sql: str, *args: object) -> Any:
        with psycopg.connect(world.url) as conn:
            conn.execute("SET LOCAL ROLE student_api_role")
            conn.execute("SELECT set_config('app.current_student_id', %s, true)", (str(sid),))
            return conn.execute(sql, args).fetchall()

    for table in ("student_gap_profiles", "gap_evidence", "probe_answers"):
        assert as_student(a, f"SELECT count(*) FROM {table}")[0][0] > 0  # noqa: S608
        assert as_student(b, f"SELECT count(*) FROM {table}")[0][0] == 0  # noqa: S608
    updated = as_student(
        b,
        "UPDATE student_gap_profiles SET posterior_alpha = 99 WHERE student_id = %s RETURNING 1",
        a,
    )
    assert updated == []
    try:
        as_student(
            b,
            "INSERT INTO gap_evidence (student_id, concept_id, answer_id, event, weight, "
            "alpha_before, beta_before, alpha_after, beta_after, confirmed_after) VALUES "
            "(%s, %s, %s, 'correct', 1, 1, 1, 1, 2, false)",
            a,
            DOMAIN,
            wrong["answer_id"],
        )
        raise AssertionError("B wrote evidence in A's name")
    except psycopg.errors.InsufficientPrivilege:
        pass
    try:
        as_student(a, "DELETE FROM gap_evidence")
        raise AssertionError("evidence is append-only")
    except psycopg.errors.InsufficientPrivilege:
        pass


def test_unload_removes_gap_rows_probe_answers_and_evidence(world: World, answer: Answer) -> None:
    wrong = answer(question_id="FIX_Q01", option_label=Q01_MIS).json()
    probe(world, wrong, probe_miss(wrong))

    with psycopg.connect(world.url, autocommit=True) as conn:
        removed = fixture.unload(conn)

    assert removed["gap_evidence"] == 2
    assert removed["probe_answers"] == 1
    assert removed["student_gap_profiles"] == 1
