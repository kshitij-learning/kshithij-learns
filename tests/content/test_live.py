"""B48 on a real database: an admin decides which release of each chapter students get. Two
chapters live at once, going back, going offline, the pin's hand-over, and what never changes
under a student (an answer given, a test started)."""

import json
from collections.abc import Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import psycopg
import pytest

from kshitij.content.live import Live, LiveVersions
from kshitij.content.release import shuffled
from kshitij.db import demo_seed, migrate
from kshitij.demo.api import demo_version
from kshitij.kernel.db import runtime_transaction
from kshitij.practice.content import ContentCache
from kshitij.tutor import tools
from tests.practice.conftest import World, build
from tools import dev_token

P, Q = "MAT.P", "MAT.Q"
URL = "/v1/content/chapters/{}/live"


def release(conn: psycopg.Connection[Any], chapter: str, version: str, state: str) -> None:
    """A release of the chapter's one question, with a fallback card on its wrong option."""
    conn.execute(
        "INSERT INTO content_versions (version_id, label, fixture, created_by, scope_id) "
        "VALUES (%s, 't', false, 't', %s)",
        (version, chapter),
    )
    card = {
        "card_type": "concept_fallback", "reason": "unmapped_option", "concept_id": f"{chapter}.T",
        "concept_name": "Topic", "solution_path": [f"From {version}."], "top_misconceptions": [],
        "prereq_hints": [], "probe": None,
        "provenance": {"content_version": version, "fixture": False, "misconception_id": None,
                       "distractor_template_id": None, "approved_by": "t", "approved_at": None},
    }  # fmt: skip
    conn.execute(
        "INSERT INTO diagnostic_cards (content_version, question_id, option_id, card_type, "
        "concept_id, card) SELECT %s, question_id, option_id, 'concept_fallback', %s, %s "
        "FROM question_options WHERE question_id = %s AND NOT is_correct",
        (version, f"{chapter}.T", json.dumps(card), f"Q_{chapter}"),
    )
    if state == "published":
        conn.execute(
            "UPDATE content_versions SET state = 'published', published_by = 't', "
            "published_at = now() WHERE version_id = %s",
            (version,),
        )


@pytest.fixture
def world(database_url: str, tmp_path: Path) -> Iterator[World]:
    """Chapters P (v1 and v2 published, v3 a draft) and Q (v1 published); P's v1 is pinned."""
    migrate.main(["upgrade", "head"])
    dev_token.init(tmp_path)
    with psycopg.connect(database_url, autocommit=True) as conn:
        for cid, level, parent, name in (
            ("MAT", 1, None, "Mathematics"), (P, 2, "MAT", "Parabolas"),
            (Q, 2, "MAT", "Quadratics"),
            (f"{P}.T", 5, P, "Focus of a parabola"), (f"{Q}.T", 5, Q, "Roots of a quadratic"),
        ):  # fmt: skip
            conn.execute(
                "INSERT INTO concept_nodes (concept_id, subject, level, parent_id, name, status) "
                "VALUES (%s, 'Mathematics', %s, %s, %s, 'published')",
                (cid, level, parent, name),
            )
        for chapter in (P, Q):
            conn.execute(
                "INSERT INTO node_manifest (concept_id, subject, chapter, topic_group, position) "
                "VALUES (%s, 'Mathematics', %s, %s, %s)",
                (f"{chapter}.T", chapter, chapter, 0 if chapter == P else 1),
            )
            conn.execute(
                "INSERT INTO questions (question_id, exam_type, subject, question_text, "
                "question_type, correct_answer, order_in_paper, section, primary_concept_id, "
                "status) VALUES (%s, 'jee_mains', 'Mathematics', 'Find it.', 'MCQ', 'B', 1, "
                "'Section A', %s, 'published')",
                (f"Q_{chapter}", f"{chapter}.T"),
            )
            for label in ("A", "B"):
                conn.execute(
                    "INSERT INTO question_options (question_id, option_label, option_text, "
                    "is_correct) VALUES (%s, %s, %s, %s)",
                    (f"Q_{chapter}", label, label, label == "B"),
                )
        conn.execute("INSERT INTO manifest_locks (subject, locked_by) VALUES ('Mathematics', 't')")
        release(conn, P, "mat-p-v1", "published")
        release(conn, P, "mat-p-v2", "published")
        release(conn, P, "mat-p-v3", "draft")
        release(conn, Q, "mat-q-v1", "published")
        student, _ = demo_seed.student(conn, "student-a", "A", "t")
        for uid in ("ops", "faculty", "admin"):
            conn.execute(
                "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES (%s, %s, 't')",
                (uid, uid),
            )
    with build(database_url, tmp_path, content_version="mat-p-v1") as client:
        yield World(client, database_url, tmp_path, {"student-a": student})


def go(world: World, chapter: str, version: str | None, uid: str = "admin") -> Any:
    return world.client.put(
        URL.format(chapter), json={"version_id": version}, headers=world.auth(uid)
    )


def get(world: World, path: str, uid: str = "student-a") -> Any:
    return world.client.get(path, headers=world.auth(uid))


def answer(world: World, chapter: str, key: str, **body: Any) -> Any:
    return world.client.post(
        "/v1/answers",
        json={"question_id": f"Q_{chapter}", "option_label": "A", **body},
        headers={**world.auth("student-a"), "Idempotency-Key": key},
    )


def start_test(world: World, chapter: str) -> Any:
    return world.client.post(
        "/v1/chapter-tests",
        json={"chapter_id": chapter, "size": 5},
        headers=world.auth("student-a"),
    )


def test_two_chapters_are_live_at_once_and_each_question_uses_its_own_version(
    world: World,
) -> None:
    before = get(world, "/v1/topics").json()
    off = answer(world, Q, "k0")
    put = go(world, Q, "mat-q-v1")
    after = get(world, "/v1/topics")
    p, q = answer(world, P, "k1").json(), answer(world, Q, "k2").json()
    asked = get(world, f"/v1/practice/next?concept_id={Q}")
    # over both chapters: the one practised longest ago comes round again
    subject = get(world, "/v1/practice/next?concept_id=MAT")

    assert before["content_versions"] == ["mat-p-v1"]  # the pin serves its own chapter
    assert [t["concept_id"] for t in before["topics"]] == ["MAT", P, f"{P}.T"]
    assert (off.status_code, off.json()["code"]) == (404, "not_found")
    assert put.status_code == 200, put.text
    assert put.json() == {
        "chapter_id": Q, "version_id": "mat-q-v1", "previous_id": None, "changed": True
    }  # fmt: skip
    assert after.json()["content_versions"] == ["mat-p-v1", "mat-q-v1"]
    assert after.headers["x-content-version"] == "mat-p-v1, mat-q-v1"
    assert [(t["concept_id"], t["questions"]) for t in after.json()["topics"]] == [
        ("MAT", 2), (P, 1), (f"{P}.T", 1), (Q, 1), (f"{Q}.T", 1)
    ]  # fmt: skip
    assert (p["content_version"], q["content_version"]) == ("mat-p-v1", "mat-q-v1")
    assert q["card"]["solution_path"] == ["From mat-q-v1."]
    assert asked.json()["question"]["question_id"] == f"Q_{Q}"
    assert asked.headers["x-content-version"] == "mat-q-v1"
    assert subject.json()["questions_in_topic"] == 2
    assert subject.json()["question"]["question_id"] == f"Q_{P}"


def test_going_back_and_offline_and_what_a_student_has_begun_stays(world: World) -> None:
    given = answer(world, P, "k1").json()
    test = start_test(world, P).json()
    assert go(world, P, "mat-p-v2").json()["previous_id"] == "mat-p-v1"  # it replaced the pin
    newer = answer(world, P, "k2").json()
    in_test = answer(world, P, "k3", chapter_test_id=test["test_id"])
    finished = world.client.post(
        f"/v1/chapter-tests/{test['test_id']}/finish", headers=world.auth("student-a")
    )
    report = get(world, f"/v1/reports/{given['answer_id']}").json()
    back = go(world, P, "mat-p-v1")
    again = go(world, P, "mat-p-v1")
    older = answer(world, P, "k4").json()
    offline = go(world, P, None)
    gone = get(world, "/v1/topics")
    kept = get(world, f"/v1/reports/{given['answer_id']}")
    build_view = get(world, f"/v1/content/chapters/{P}", "faculty").json()

    assert newer["content_version"] == "mat-p-v2"
    assert in_test.status_code == 201, in_test.text
    assert in_test.json()["content_version"] == "mat-p-v1"  # the test keeps its version
    assert finished.json()["answers"][0]["card"]["solution_path"] == ["From mat-p-v1."]
    assert report["card"] == given["card"]
    assert back.json()["changed"] is True
    assert again.json()["changed"] is False
    assert older["content_version"] == "mat-p-v1"
    assert offline.json()["previous_id"] == "mat-p-v1"
    # Offline overrides the pin; with nothing else live there is no content at all.
    assert (gone.status_code, gone.json()["code"]) == (503, "no_content")
    assert kept.status_code == 200
    assert build_view["live_version"] is None
    assert [h["version_id"] for h in build_view["live_history"]] == [None, "mat-p-v1", "mat-p-v2"]
    assert {h["changed_by"] for h in build_view["live_history"]} == {"admin"}
    assert not any(r["served"] for r in build_view["releases"])


def test_only_an_admin_and_only_a_published_release_of_that_chapter(world: World) -> None:
    refused = [go(world, P, "mat-p-v2", uid).status_code for uid in ("ops", "faculty", "student-a")]
    draft = go(world, P, "mat-p-v3")
    other = go(world, P, "mat-q-v1")
    unknown = go(world, "MAT.NOPE", None)
    topic = go(world, f"{P}.T", None)
    listed = get(world, "/v1/content/chapters", "ops").json()["chapters"]

    assert refused == [403, 403, 403]
    assert (draft.status_code, draft.json()["code"]) == (409, "not_published")
    assert (other.status_code, unknown.status_code, topic.status_code) == (404, 404, 404)
    assert world.rows("SELECT count(*) FROM live_changes") == [(0,)]
    by = {c["chapter_id"]: c for c in listed}
    # the newest release is a draft, and the list still says what students have
    assert (by[P]["release"]["version_id"], by[P]["live_version"]) == ("mat-p-v3", "mat-p-v1")
    assert by[Q]["live_version"] is None


def test_the_database_refuses_what_the_route_would(world: World) -> None:
    insert = (
        "INSERT INTO live_changes (chapter_id, version_id, changed_by) VALUES ('MAT.P', %s, 't')"
    )
    with psycopg.connect(world.url, autocommit=True) as conn:
        for version in ("mat-p-v3", "mat-q-v1"):
            with pytest.raises(psycopg.errors.RaiseException, match="not a published release"):
                conn.execute(insert, (version,))
        conn.execute(insert, ("mat-p-v2",))
        for sql in ("UPDATE live_changes SET changed_by = 'x'", "DELETE FROM live_changes",
                    "TRUNCATE live_changes"):  # fmt: skip
            with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
                conn.execute(sql)


def test_the_pin_can_be_removed_once_each_chapter_has_its_own_row(world: World) -> None:
    go(world, P, "mat-p-v2")
    go(world, Q, "mat-q-v1")
    with build(world.url, world.keys) as unpinned:
        ready = unpinned.get("/readyz").json()
    with build(world.url, world.keys, content_version="missing-v1") as broken:
        missing = broken.get("/readyz")

    assert ready["content_versions"] == ["mat-p-v2", "mat-q-v1"]
    assert (missing.status_code, missing.json()["code"]) == (503, "not_ready")


def test_a_test_over_two_chapters_is_refused(world: World) -> None:
    go(world, Q, "mat-q-v1")
    subject, one = start_test(world, "MAT"), start_test(world, Q)

    assert (subject.status_code, subject.json()["code"]) == (422, "several_chapters")
    assert one.json()["content_version"] == "mat-q-v1"


def test_a_question_that_moved_chapters_is_served_once(world: World) -> None:
    """Q's question is mapped to P after Q's release: both live versions still work."""
    go(world, Q, "mat-q-v1")
    with psycopg.connect(world.url, autocommit=True) as conn:
        conn.execute(
            "UPDATE questions SET primary_concept_id = 'MAT.P.T' WHERE question_id = 'Q_MAT.Q'"
        )
    topics = get(world, "/v1/topics").json()["topics"]
    test = start_test(world, P)

    assert next(t["questions"] for t in topics if t["concept_id"] == "MAT") == 2
    assert test.status_code == 201, test.text
    assert test.json()["content_version"] == "mat-p-v1"


class OwnPool:
    def __init__(self, url: str) -> None:
        self.url = url

    @asynccontextmanager
    async def connection(self, timeout: float | None = None) -> Any:
        async with await psycopg.AsyncConnection.connect(self.url) as conn:
            yield conn


async def test_the_tutor_finds_only_live_chapters(world: World) -> None:
    """Approving a release publishes its concepts; the tutor waits until the chapter is live."""
    pool: Any = OwnPool(world.url)

    async def ask(versions: tuple[str, ...], tool: str, **args: Any) -> dict[str, Any]:
        sid = world.students["student-a"]
        async with runtime_transaction(pool, sid) as conn:
            return await tools.call(tools.Context(conn, sid, versions, ContentCache()), tool, args)

    one = await ask(("mat-p-v1",), "search_concepts", query="ra")
    both = await ask(("mat-p-v1", "mat-q-v1"), "search_concepts", query="ra")
    subject = await ask(("mat-p-v1",), "search_concepts", query="math")
    hidden = await ask(("mat-p-v1",), "get_concept_summary", concept_id=f"{Q}.T")
    shown = await ask(("mat-p-v1", "mat-q-v1"), "get_concept_summary", concept_id=f"{Q}.T")

    assert one["ids"] == [f"concept:{P}", f"concept:{P}.T"]
    assert set(both["ids"]) == {*one["ids"], f"concept:{Q}", f"concept:{Q}.T"}
    assert subject["ids"] == ["concept:MAT"]  # above every chapter, so always found
    assert hidden["ids"] == []
    assert shown["name"] == "Roots of a quadratic"


async def test_a_change_reaches_other_instances_within_seconds(world: World) -> None:
    now = [0.0]
    other = LiveVersions(OwnPool(world.url), None, clock=lambda: now[0])  # type: ignore[arg-type]
    first = (await other.current()).versions
    go(world, Q, "mat-q-v1")
    now[0] = 4.9
    held = (await other.current()).versions
    now[0] = 5.0
    fresh = (await other.current()).versions

    assert (first, held, fresh) == ((), (), ("mat-q-v1",))


async def test_the_demo_stays_on_its_own_chapter_beside_others() -> None:
    async def version(**live: str) -> str:
        async def current() -> Live:
            return Live({k.replace("_", "."): v for k, v in live.items()})

        held = SimpleNamespace(current=current)
        state = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(live=held)))
        return await demo_version(state)  # type: ignore[arg-type]

    assert (
        await version(MAT_ALGEBRA="mat-algebra-v1", MAT_CONICS="mat-conics-v3") == "mat-conics-v3"
    )
    assert await version(MAT_ALGEBRA="mat-algebra-v1") == "mat-algebra-v1"


def options(*texts: str) -> list[dict[str, Any]]:
    return [{"label": label, "text": t} for label, t in zip("ABCD", texts, strict=False)]


def test_probe_options_are_mixed_with_their_key() -> None:
    where = []
    for probe_id in range(1, 41):
        mixed, key = shuffled(probe_id, "Which?", options("w1", "right", "w2", "w3"), "B")
        assert (mixed, key) == shuffled(probe_id, "Which?", options("w1", "right", "w2", "w3"), "B")
        assert [o["label"] for o in mixed] == ["A", "B", "C", "D"]
        assert {o["text"] for o in mixed} == {"w1", "right", "w2", "w3"}
        assert next(o["text"] for o in mixed if o["label"] == key) == "right"
        where.append(key)
    assert set(where) == {"A", "B", "C", "D"}


@pytest.mark.parametrize("last", ["None of the above", "Both A and C", "All of these"])
def test_a_probe_that_names_its_options_keeps_their_order(last: str) -> None:
    given = options("1", "2", "3", last)
    for probe_id in range(1, 10):
        assert shuffled(probe_id, "Which?", given, "B") == (given, "B")
