"""Tutor conversations, messages and steps (B32). Every function runs inside
`runtime_transaction`, so row-level security limits it to the signed-in student."""

import datetime
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from kshitij.practice.content import Conn


@dataclass(frozen=True)
class Message:
    message_id: int
    role: str
    text: str
    citations: list[str]
    outcome: str | None
    created_at: datetime.datetime


async def conversation(conn: Conn, student_id: UUID, conversation_id: UUID | None) -> UUID | None:
    """The conversation to continue (None if it is not this student's), or a new one."""
    if conversation_id is not None:
        row = await (
            await conn.execute(
                "UPDATE tutor_conversations SET updated_at = now() WHERE conversation_id = %s "
                "RETURNING conversation_id",
                (conversation_id,),
            )
        ).fetchone()
        return conversation_id if row else None
    row = await (
        await conn.execute(
            "INSERT INTO tutor_conversations (student_id) VALUES (%s) RETURNING conversation_id",
            (student_id,),
        )
    ).fetchone()
    assert row is not None  # noqa: S101 - INSERT ... RETURNING
    assert isinstance(row[0], UUID)  # noqa: S101
    return row[0]


async def sent_today(conn: Conn, student_id: UUID) -> int:
    """Messages the student has sent today (UTC), for the daily cap (D10)."""
    row = await (
        await conn.execute(
            "SELECT count(*) FROM tutor_messages WHERE student_id = %s AND role = 'student' "
            "AND created_at >= date_trunc('day', now())",
            (student_id,),
        )
    ).fetchone()
    return int(str(row[0])) if row else 0


async def add(
    conn: Conn,
    student_id: UUID,
    conversation_id: UUID,
    role: str,
    text: str,
    *,
    citations: tuple[str, ...] = (),
    outcome: str | None = None,
    cost: Decimal | None = None,
    latency_ms: int | None = None,
) -> int:
    row = await (
        await conn.execute(
            "INSERT INTO tutor_messages (conversation_id, student_id, role, text, citations, "
            "outcome, cost_usd, latency_ms) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
            "RETURNING message_id",
            (
                conversation_id,
                student_id,
                role,
                text,
                json.dumps(list(citations)),
                outcome,
                cost,
                latency_ms,
            ),
        )
    ).fetchone()
    assert row is not None  # noqa: S101 - INSERT ... RETURNING
    return int(str(row[0]))


async def add_steps(
    conn: Conn, student_id: UUID, message_id: int, steps: list[dict[str, Any]]
) -> None:
    async with conn.cursor() as cursor:
        await cursor.executemany(
            "INSERT INTO tutor_steps (message_id, student_id, step, tool, arguments, "
            "result_ids, latency_ms) VALUES (%s, %s, %s, %s, %s, %s, %s)",
            [
                (
                    message_id,
                    student_id,
                    s["step"],
                    s["tool"],
                    json.dumps(s["arguments"]),
                    json.dumps(s["result_ids"]),
                    s["latency_ms"],
                )
                for s in steps
            ],
        )


async def messages(conn: Conn, conversation_id: UUID) -> list[Message] | None:
    """The conversation's messages in order, or None if it is not this student's."""
    found = await (
        await conn.execute(
            "SELECT 1 FROM tutor_conversations WHERE conversation_id = %s", (conversation_id,)
        )
    ).fetchone()
    if found is None:
        return None
    rows = await (
        await conn.execute(
            "SELECT message_id, role, text, citations, outcome, created_at FROM tutor_messages "
            "WHERE conversation_id = %s ORDER BY message_id",
            (conversation_id,),
        )
    ).fetchall()
    return [
        Message(int(str(r[0])), str(r[1]), str(r[2]), list(r[3]), r[4], r[5])  # type: ignore[call-overload, arg-type]
        for r in rows
    ]


async def latest_answer(conn: Conn, student_id: UUID) -> int | None:
    """The student's latest practice answer, for the fallback reply's link (§7.1)."""
    row = await (
        await conn.execute(
            "SELECT max(answer_id) FROM student_answers WHERE student_id = %s "
            "AND chapter_test_id IS NULL",
            (student_id,),
        )
    ).fetchone()
    return int(str(row[0])) if row and row[0] is not None else None
