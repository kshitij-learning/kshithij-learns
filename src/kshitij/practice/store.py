"""The student's own rows: answers and chapter tests (B30). Every function runs inside
`runtime_transaction`, so row-level security limits it to the signed-in student; the
`student_id` filters are for the indexes, not for safety."""

import datetime
from dataclasses import dataclass
from uuid import UUID

from kshitij.practice.content import Conn
from kshitij.practice.marking import Marked


@dataclass(frozen=True)
class AnswerRow:
    answer_id: int
    question_id: str
    option_id: int | None
    numeric_answer: str | None
    is_correct: bool
    card_id: UUID | None
    content_version: str
    chapter_test_id: UUID | None
    answered_at: datetime.datetime


@dataclass(frozen=True)
class TestRow:
    test_id: UUID
    chapter_id: str
    content_version: str
    created_at: datetime.datetime
    finished_at: datetime.datetime | None
    question_ids: tuple[str, ...]


SELECT_ANSWERS = (
    "SELECT answer_id, question_id, chosen_option_id, numeric_answer, is_correct, card_id, "
    "content_version, chapter_test_id, answered_at FROM student_answers "
)


def _answer(row: tuple[object, ...]) -> AnswerRow:
    return AnswerRow(*row)  # type: ignore[arg-type]  # columns as SELECT_ANSWERS lists them


async def insert_answer(
    conn: Conn,
    student_id: UUID,
    question_id: str,
    marked: Marked,
    version: str,
    test_id: UUID | None,
) -> AnswerRow:
    row = await (
        await conn.execute(
            "INSERT INTO student_answers (student_id, question_id, chosen_option_id, "
            "numeric_answer, is_correct, misconception_shown, card_id, content_version, "
            "chapter_test_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING answer_id, "
            "question_id, chosen_option_id, numeric_answer, is_correct, card_id, content_version, "
            "chapter_test_id, answered_at",
            (
                student_id,
                question_id,
                marked.option.option_id if marked.option else None,
                marked.numeric_answer,
                marked.is_correct,
                getattr(marked.card.card, "misconception_id", None) if marked.card else None,
                marked.card.card_id if marked.card else None,
                version,
                test_id,
            ),
        )
    ).fetchone()
    assert row is not None  # noqa: S101 - INSERT ... RETURNING
    return _answer(row)


async def answer(conn: Conn, answer_id: int) -> AnswerRow | None:
    row = await (
        await conn.execute(SELECT_ANSWERS + "WHERE answer_id = %s", (answer_id,))
    ).fetchone()
    return _answer(row) if row else None


async def last_practised(
    conn: Conn, student_id: UUID, question_ids: list[str]
) -> dict[str, datetime.datetime]:
    """When the student last answered each of these questions in practice."""
    rows = await (
        await conn.execute(
            "SELECT question_id, max(answered_at) FROM student_answers "
            "WHERE student_id = %s AND question_id = ANY(%s) AND chapter_test_id IS NULL "
            "GROUP BY question_id",
            (student_id, question_ids),
        )
    ).fetchall()
    return {str(r[0]): r[1] for r in rows if isinstance(r[1], datetime.datetime)}


async def create_test(
    conn: Conn, student_id: UUID, chapter_id: str, version: str, question_ids: list[str]
) -> UUID:
    row = await (
        await conn.execute(
            "INSERT INTO chapter_tests (student_id, chapter_id, content_version) "
            "VALUES (%s, %s, %s) RETURNING test_id",
            (student_id, chapter_id, version),
        )
    ).fetchone()
    assert row is not None  # noqa: S101 - INSERT ... RETURNING
    assert isinstance(row[0], UUID)  # noqa: S101
    async with conn.cursor() as cursor:
        await cursor.executemany(
            "INSERT INTO chapter_test_questions (test_id, position, question_id) "
            "VALUES (%s, %s, %s)",
            [(row[0], position, qid) for position, qid in enumerate(question_ids, start=1)],
        )
    return row[0]


async def get_test(conn: Conn, test_id: UUID, *, lock: bool = False) -> TestRow | None:
    """The test and its questions in order. `lock` holds it against a concurrent finish (or,
    when finishing, against a concurrent answer)."""
    row = await (
        await conn.execute(
            "SELECT test_id, chapter_id, content_version, created_at, finished_at "
            "FROM chapter_tests WHERE test_id = %s" + (" FOR UPDATE" if lock else ""),
            (test_id,),
        )
    ).fetchone()
    if row is None:
        return None
    questions = await (
        await conn.execute(
            "SELECT question_id FROM chapter_test_questions WHERE test_id = %s ORDER BY position",
            (test_id,),
        )
    ).fetchall()
    return TestRow(*row, tuple(str(q[0]) for q in questions))  # type: ignore[arg-type, call-arg]


async def answers_of_test(conn: Conn, test_id: UUID) -> list[AnswerRow]:
    rows = await (
        await conn.execute(
            SELECT_ANSWERS + "WHERE chapter_test_id = %s ORDER BY answer_id",
            (test_id,),
        )
    ).fetchall()
    return [_answer(r) for r in rows]


async def finish(conn: Conn, test_id: UUID) -> None:
    await conn.execute(
        "UPDATE chapter_tests SET finished_at = now() WHERE test_id = %s AND finished_at IS NULL",
        (test_id,),
    )


async def recent_answers(conn: Conn, student_id: UUID, limit: int) -> list[AnswerRow]:
    """The student's latest answers whose marks are visible: practice answers, and answers
    in finished chapter tests (B32 tutor)."""
    rows = await (
        await conn.execute(
            "SELECT answer_id, question_id, chosen_option_id, numeric_answer, is_correct, "
            "card_id, content_version, chapter_test_id, answered_at FROM student_answers "
            "WHERE student_id = %s AND (chapter_test_id IS NULL OR chapter_test_id IN "
            "(SELECT test_id FROM chapter_tests WHERE finished_at IS NOT NULL)) "
            "ORDER BY answered_at DESC, answer_id DESC LIMIT %s",
            (student_id, limit),
        )
    ).fetchall()
    return [_answer(r) for r in rows]
