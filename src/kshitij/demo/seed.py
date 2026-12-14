"""Demo accounts and their history (baseline §3 Demo 1; B45), dev and staging only.

Three accounts with fixed Identity Platform ids (B45 decision 1): Asha, a student with a
short practice history; a fresh student with none; and an admin who can reset the demo.
Asha's history is written through the same service code a real student's answers take
(marking, cards, gap updates, probes, a finished chapter test), so everything the demo
shows is real. Seeding is idempotent; a reset removes the demo students' own rows (0017's
policies allow nothing else) and seeds again.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from kshitij.content.cards import MisconceptionCard
from kshitij.kernel.db import runtime_transaction
from kshitij.practice import gap_store, store
from kshitij.practice.content import Conn, ContentCache, Question
from kshitij.practice.marking import mark

Pool = AsyncConnectionPool[AsyncConnection[tuple[object, ...]]]
BY = "demo-seed"


@dataclass(frozen=True)
class Account:
    auth_uid: str
    name: str
    roles: tuple[str, ...]
    history: bool = False


ACCOUNTS = (
    Account("demo-student-asha", "Asha (demo)", ("student",), history=True),
    Account("demo-student-fresh", "Fresh student (demo)", ("student",)),
    Account("demo-admin", "Demo admin", ("admin", "ops", "faculty")),
)

CHAPTER_LEVEL = 2  # concept_nodes.level: 1 subject, 2 chapter

# Asha's practice and her finished chapter test are not hard-coded to question ids: the demo
# runs on whatever content version is pinned (the fixture once, `mat-conics-v1` now), so the
# script is drawn from that version's cards, the same way every time for the same version.
# A pick is "right", "slip", "misconception:<id>" or a numeric value; "probe" answers the last
# card's probe wrongly.


@dataclass(frozen=True)
class Script:
    focus: str  # the concept whose gap Asha's history confirms
    practice: tuple[tuple[str, str], ...]
    test: tuple[tuple[str, str], ...]


def _wrong_number(question: Question) -> str:
    return "0" if question.correct_answer.strip() != "0" else "1"


def script(questions: Sequence[Question]) -> Script:
    """Asha's story on these questions (served order is by question id, so it is stable):
    two misconception answers in one concept, each followed by a wrong probe (her gap there
    is confirmed), right answers elsewhere, one slip and one wrong number where the version
    has them; then a five-question chapter test she gets 2 of 5 right."""
    mis: list[tuple[Question, str]] = []
    for q in questions:
        for option in q.options:
            stored = q.cards.get(option.option_id)
            if stored is not None and isinstance(stored.card, MisconceptionCard):
                mis.append((q, stored.card.misconception_id))
    if not mis:
        raise ValueError("the version has no misconception card to build the demo on")
    by_concept: dict[str, list[tuple[Question, str]]] = {}
    for q, mid in mis:
        by_concept.setdefault(q.concept_id, []).append((q, mid))
    focus = min(by_concept, key=lambda c: (-len({q.question_id for q, _ in by_concept[c]}), c))
    in_focus = by_concept[focus]
    first = in_focus[0]
    second = next((m for m in in_focus if m[0].question_id != first[0].question_id), first)
    used = {first[0].question_id, second[0].question_id}
    mcq = [q for q in questions if q.question_type == "MCQ" and q.question_id not in used]
    rights = [q for q in mcq if q.concept_id != focus] + [q for q in mcq if q.concept_id == focus]
    slip = next(
        (
            q
            for q in questions
            if q.question_id not in used
            and any(c.card.card_type == "execution_slip" for c in q.cards.values())
        ),
        None,
    )
    numeric = next((q for q in questions if q.question_type == "numeric"), None)
    practice: list[tuple[str, str]] = [
        (first[0].question_id, f"misconception:{first[1]}"),
        ("", "probe"),
    ]
    if rights:
        practice.append((rights[0].question_id, "right"))
    practice += [(second[0].question_id, f"misconception:{second[1]}"), ("", "probe")]
    if slip is not None:
        practice.append((slip.question_id, "slip"))
    practice += [(q.question_id, "right") for q in rights[1:3]]
    if numeric is not None:
        practice.append((numeric.question_id, _wrong_number(numeric)))
    # The test: two right, three wrong, five different questions where the version has five.
    wrong: list[tuple[str, str]] = []
    for q, mid in mis:  # one misconception answer per question
        if q.question_id not in {w[0] for w in wrong}:
            wrong.append((q.question_id, f"misconception:{mid}"))
    if slip is not None:
        wrong.append((slip.question_id, "slip"))
    if numeric is not None:
        wrong.append((numeric.question_id, _wrong_number(numeric)))
    test: list[tuple[str, str]] = []
    for item in [*((q.question_id, "right") for q in rights[:2]), *wrong]:
        if len(test) < 5 and item[0] not in {t[0] for t in test}:
            test.append(item)
    return Script(focus, tuple(practice), tuple(test))


async def chapter_of(conn: Conn, concept_id: str) -> str:
    """The chapter (level 2) above a concept, for the chapter test."""
    row = await (
        await conn.execute(
            "WITH RECURSIVE up AS (SELECT concept_id, parent_id, level FROM concept_nodes "
            "WHERE concept_id = %s UNION ALL SELECT c.concept_id, c.parent_id, c.level "
            "FROM concept_nodes c JOIN up ON c.concept_id = up.parent_id) "
            "SELECT concept_id FROM up WHERE level = %s",
            (concept_id, CHAPTER_LEVEL),
        )
    ).fetchone()
    return str(row[0]) if row else concept_id


def choice(question: Question, pick: str) -> tuple[str | None, str | None]:
    """(option_label, numeric_answer) for a scripted pick on this question."""
    if question.question_type == "numeric":
        return None, question.correct_answer if pick == "right" else pick
    if pick == "right":
        return question.key, None
    for option in question.options:
        stored = question.cards.get(option.option_id)
        if stored is None:
            continue
        card = stored.card
        kind = card.card_type
        if pick == "slip" and kind == "execution_slip":
            return option.label, None
        if pick == "unmapped" and getattr(card, "reason", None) == "unmapped_option":
            return option.label, None
        if (
            pick.startswith("misconception:")
            and getattr(card, "misconception_id", None) == (pick.split(":", 1)[1])
        ):
            return option.label, None
    raise ValueError(f"{question.question_id} has no option for {pick!r}")


async def answer(
    conn: Conn,
    cache: ContentCache,
    sid: UUID,
    version: str,
    question_id: str,
    pick: str,
    test_id: UUID | None = None,
) -> tuple[store.AnswerRow, Question, Any]:
    question, _ = await cache.question(conn, version, question_id)
    if question is None:
        raise ValueError(f"{question_id} is not served in {version}")
    label, numeric = choice(question, pick)
    marked = mark(question, label, numeric)
    row = await store.insert_answer(conn, sid, question_id, marked, version, test_id)
    if test_id is None:
        await gap_store.record_answer(
            conn, cache, sid, row.answer_id, version, question, marked.card
        )
    return row, question, marked.card


async def history(conn: Conn, cache: ContentCache, sid: UUID, version: str) -> dict[str, int]:
    """Asha's practice, two wrong probes, and a finished chapter test."""
    plan = script(await cache.served(conn, version))
    answers = probes = 0
    last: tuple[store.AnswerRow, Question, Any] | None = None
    for question_id, pick in plan.practice:
        if pick == "probe":
            assert last is not None  # noqa: S101 - a probe follows a wrong answer
            assert last[2] is not None  # noqa: S101
            row, question, card = last
            probe = card.card.probe
            wrong = next(o.label for o in probe.options if o.label != probe.correct_label)
            probe_answer_id, _ = await gap_store.insert_probe_answer(
                conn, sid, row.answer_id, probe.probe_id, wrong, False
            )
            found = await gap_store.changes(
                conn, cache, version, question, "probe_wrong", probe.misconception_id
            )
            await gap_store.apply(conn, sid, row.answer_id, found, probe_answer_id)
            probes += 1
            continue
        last = await answer(conn, cache, sid, version, question_id, pick)
        answers += 1
    chapter = await chapter_of(conn, plan.focus)
    test_id = await store.create_test(conn, sid, chapter, version, [q for q, _ in plan.test])
    rows = []
    for question_id, pick in plan.test:
        rows.append(await answer(conn, cache, sid, version, question_id, pick, test_id))
    await store.finish(conn, test_id)
    for row, question, card in rows:
        await gap_store.record_answer(conn, cache, sid, row.answer_id, version, question, card)
    return {"answers": answers + len(plan.test), "probe_answers": probes, "chapter_tests": 1}


async def seed(pool: Pool, cache: ContentCache, version: str) -> list[dict[str, Any]]:
    """Create what is missing: the students, their roles, Asha's history. Idempotent."""
    out = []
    for account in ACCOUNTS:
        async with pool.connection() as conn, conn.transaction():
            sid: UUID | None = None
            if "student" in account.roles:
                row = await (
                    await conn.execute(
                        "INSERT INTO students (student_id, name, target_exam, auth_uid, demo) "
                        "VALUES (gen_random_uuid(), %s, 'JEE Main', %s, true) "
                        "ON CONFLICT (auth_uid) DO UPDATE SET demo = true RETURNING student_id",
                        (account.name, account.auth_uid),
                    )
                ).fetchone()
                assert row is not None  # noqa: S101 - INSERT ... RETURNING
                assert isinstance(row[0], UUID)  # noqa: S101
                sid = row[0]
            for role in account.roles:
                await conn.execute(
                    "INSERT INTO user_roles (auth_uid, role, granted_by) SELECT %s, %s, %s "
                    "WHERE NOT EXISTS (SELECT 1 FROM user_roles WHERE auth_uid = %s "
                    "AND role = %s AND revoked_at IS NULL)",
                    (account.auth_uid, role, BY, account.auth_uid, role),
                )
        seeded: dict[str, int] = {}
        if account.history and sid is not None:
            async with runtime_transaction(pool, sid) as conn:
                done = await (
                    await conn.execute(
                        "SELECT count(*) FROM student_answers WHERE student_id = %s", (sid,)
                    )
                ).fetchone()
                if done is not None and int(str(done[0])) == 0:
                    seeded = await history(conn, cache, sid, version)
        out.append(
            {
                "auth_uid": account.auth_uid,
                "roles": list(account.roles),
                "student": sid is not None,
                "seeded": seeded,
            }
        )
    return out


# Children before parents; the tutor's checkpoints are keyed by conversation id. 0017's
# policies let the service delete only demo students' rows, whatever these say.
THREADS = (
    "SELECT conversation_id::text FROM tutor_conversations "
    "WHERE student_id IN (SELECT student_id FROM students WHERE demo)"
)
RESET: Sequence[tuple[str, str]] = (
    ("checkpoint_writes", "DELETE FROM checkpoint_writes WHERE thread_id IN (" + THREADS + ")"),  # noqa: S608
    ("checkpoint_blobs", "DELETE FROM checkpoint_blobs WHERE thread_id IN (" + THREADS + ")"),  # noqa: S608
    ("checkpoints", "DELETE FROM checkpoints WHERE thread_id IN (" + THREADS + ")"),  # noqa: S608
    (
        "tutor_conversations",
        "DELETE FROM tutor_conversations "
        "WHERE student_id IN (SELECT student_id FROM students WHERE demo)",
    ),
    (
        "gap_evidence",
        "DELETE FROM gap_evidence WHERE student_id IN (SELECT student_id FROM students WHERE demo)",
    ),
    (
        "probe_answers",
        "DELETE FROM probe_answers "
        "WHERE student_id IN (SELECT student_id FROM students WHERE demo)",
    ),
    (
        "student_answers",
        "DELETE FROM student_answers "
        "WHERE student_id IN (SELECT student_id FROM students WHERE demo)",
    ),
    (
        "chapter_tests",
        "DELETE FROM chapter_tests "
        "WHERE student_id IN (SELECT student_id FROM students WHERE demo)",
    ),
    (
        "student_gap_profiles",
        "DELETE FROM student_gap_profiles "
        "WHERE student_id IN (SELECT student_id FROM students WHERE demo)",
    ),
)


async def reset(pool: Pool, cache: ContentCache, version: str) -> dict[str, Any]:
    """Remove every demo student's rows, then seed again: back to the start state."""
    removed: dict[str, int] = {}
    async with pool.connection() as conn, conn.transaction():
        # The student policies read this setting and refuse to run without it; a placeholder
        # id that matches no student, so only 0017's demo policies let rows through.
        await conn.execute(
            "SELECT set_config('app.current_student_id', '00000000-0000-0000-0000-000000000000', "
            "true)"
        )
        for name, sql in RESET:
            cursor = await conn.execute(sql)
            removed[name] = cursor.rowcount
    return {"removed": removed, "accounts": await seed(pool, cache, version)}


async def _run(command: str, url: str, version: str) -> dict[str, Any]:  # pragma: no cover
    pool: Pool = AsyncConnectionPool(url, open=False)
    await pool.open()
    try:
        from kshitij.demo.review import DEMO_KINDS, stage
        from kshitij.review.queue import ReviewQueue

        cache = ContentCache()
        out: dict[str, Any] = (
            await reset(pool, cache, version)
            if command == "reset"
            else {"accounts": await seed(pool, cache, version)}
        )
        out["review_items_staged"] = await stage(ReviewQueue(pool, dict(DEMO_KINDS)), version)
        return out
    finally:
        await pool.close()


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - the admin job's entry
    """`python -m kshitij.demo.seed seed|reset`: the same as the endpoints, for the admin job
    and local runs. Refused outside dev and staging."""
    import argparse
    import asyncio
    import json
    import os

    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("command", choices=["seed", "reset"])
    parser.add_argument("--version", default=os.environ.get("KSHITIJ_CONTENT_VERSION", ""))
    args = parser.parse_args(argv)
    if os.environ.get("DEPLOY_ENVIRONMENT") not in ("dev", "staging"):
        print("the demo exists only in dev and staging (DEPLOY_ENVIRONMENT)")
        return 2
    result = asyncio.run(_run(args.command, os.environ["DATABASE_URL"], args.version))
    print(json.dumps(result))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
