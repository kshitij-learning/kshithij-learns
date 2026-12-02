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

from kshitij.kernel.db import runtime_transaction
from kshitij.practice import gap_store, store
from kshitij.practice.content import Conn, ContentCache, Question
from kshitij.practice.marking import mark

Pool = AsyncConnectionPool[AsyncConnection[tuple[object, ...]]]
CHAPTER = "FIX.MAT.FUNC"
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

# Asha's practice, in order: (question, what she picks). "right", "slip", "unmapped",
# "misconception:<id>" or a numeric value; "probe" answers the last card's probe wrongly.
PRACTICE: tuple[tuple[str, str], ...] = (
    ("FIX_Q01", "misconception:FIX.MIS.FUNC_DOMAIN.01"),
    ("", "probe"),
    ("FIX_Q02", "right"),
    ("FIX_Q06", "misconception:FIX.MIS.FUNC_DOMAIN.02"),
    ("", "probe"),
    ("FIX_Q05", "slip"),
    ("FIX_Q03", "right"),
    ("FIX_Q09", "4"),
    ("FIX_Q04", "right"),
    ("FIX_Q07", "right"),
)
# A finished chapter test with a fixed draw, so the story is the same every time: 2 of 5.
TEST: tuple[tuple[str, str], ...] = (
    ("FIX_Q02", "right"),
    ("FIX_Q04", "misconception:FIX.MIS.FUNC_DOMAIN.04"),
    ("FIX_Q07", "misconception:FIX.MIS.FUNC_DOMAIN.01"),
    ("FIX_Q08", "right"),
    ("FIX_Q10", "5"),
)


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
    answers = probes = 0
    last: tuple[store.AnswerRow, Question, Any] | None = None
    for question_id, pick in PRACTICE:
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
    test_id = await store.create_test(conn, sid, CHAPTER, version, [q for q, _ in TEST])
    rows = []
    for question_id, pick in TEST:
        rows.append(await answer(conn, cache, sid, version, question_id, pick, test_id))
    await store.finish(conn, test_id)
    for row, question, card in rows:
        await gap_store.record_answer(conn, cache, sid, row.answer_id, version, question, card)
    return {"answers": answers + len(TEST), "probe_answers": probes, "chapter_tests": 1}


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
        out["review_items_staged"] = await stage(ReviewQueue(pool, dict(DEMO_KINDS)))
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
