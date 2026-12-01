"""Gap profiles and their evidence in the database (B31). Runs inside `runtime_transaction`,
so row-level security limits every read and write to the signed-in student.

An answer's update happens in the answer's own transaction (§4.2: insert the answer, update
the gap profile row). Rows are locked in concept order, so two concurrent updates for one
student cannot deadlock.
"""

import datetime
from dataclasses import dataclass
from uuid import UUID

from kshitij.practice import gaps
from kshitij.practice.content import Conn, ContentCache, Question, StoredCard

PROFILE = (
    "SELECT posterior_alpha, posterior_beta, confirmed_gap, clear_streak, total_attempts "
    "FROM student_gap_profiles WHERE student_id = %s AND concept_id = %s FOR UPDATE"
)


@dataclass(frozen=True)
class Change:
    concept_id: str
    event: gaps.Event
    weight: float


@dataclass(frozen=True)
class Evidence:
    concept_id: str
    event: str
    weight: float
    answer_id: int
    probe_answer_id: int | None
    gap_before: float
    gap_after: float
    confirmed_after: bool
    recorded_at: datetime.datetime


@dataclass(frozen=True)
class Gap:
    concept_id: str
    concept_name: str
    profile: gaps.Profile
    last_updated: datetime.datetime | None
    evidence: tuple[Evidence, ...]


async def changes(
    conn: Conn,
    cache: ContentCache,
    version: str,
    question: Question,
    event: gaps.Event,
    misconception_id: str | None,
) -> list[Change]:
    """The split of one event across concepts (doc 15 §5.1a)."""
    linked = await cache.links(conn, version, misconception_id) if misconception_id else None
    return [Change(c, event, w) for c, w in gaps.targets(question.concept_id, linked)]


def answer_event(card: StoredCard | None) -> tuple[gaps.Event, str | None]:
    """What a marked answer says about a gap, and the misconception it names, if any."""
    if card is None:
        return "correct", None
    return card.card.card_type, getattr(card.card, "misconception_id", None)


async def record_answer(
    conn: Conn,
    cache: ContentCache,
    student_id: UUID,
    answer_id: int,
    version: str,
    question: Question,
    card: StoredCard | None,
) -> None:
    event, misconception_id = answer_event(card)
    found = await changes(conn, cache, version, question, event, misconception_id)
    await apply(conn, student_id, answer_id, found)


async def apply(
    conn: Conn,
    student_id: UUID,
    answer_id: int,
    found: list[Change],
    probe_answer_id: int | None = None,
) -> None:
    for change in sorted(found, key=lambda c: c.concept_id):
        await conn.execute(
            "INSERT INTO student_gap_profiles (student_id, concept_id) VALUES (%s, %s) "
            "ON CONFLICT DO NOTHING",
            (student_id, change.concept_id),
        )
        row = await (await conn.execute(PROFILE, (student_id, change.concept_id))).fetchone()
        assert row is not None  # noqa: S101 - inserted above
        before = gaps.Profile(
            float(str(row[0])),
            float(str(row[1])),
            bool(row[2]),
            int(str(row[3])),
            int(str(row[4] or 0)),
        )
        after = gaps.update(before, change.event, change.weight)
        await conn.execute(
            "UPDATE student_gap_profiles SET posterior_alpha = %s, posterior_beta = %s, "
            "confirmed_gap = %s, clear_streak = %s, total_attempts = %s, last_updated = now() "
            "WHERE student_id = %s AND concept_id = %s",
            (
                after.alpha,
                after.beta,
                after.confirmed,
                after.clear_streak,
                after.attempts,
                student_id,
                change.concept_id,
            ),
        )
        await conn.execute(
            "INSERT INTO gap_evidence (student_id, concept_id, answer_id, probe_answer_id, "
            "event, weight, alpha_before, beta_before, alpha_after, beta_after, "
            "confirmed_after) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                student_id,
                change.concept_id,
                answer_id,
                probe_answer_id,
                change.event,
                change.weight,
                before.alpha,
                before.beta,
                after.alpha,
                after.beta,
                after.confirmed,
            ),
        )


async def insert_probe_answer(
    conn: Conn, student_id: UUID, answer_id: int, probe_id: int, label: str, correct: bool
) -> tuple[int, datetime.datetime]:
    row = await (
        await conn.execute(
            "INSERT INTO probe_answers (student_id, answer_id, probe_id, option_label, "
            "is_correct) VALUES (%s, %s, %s, %s, %s) RETURNING probe_answer_id, answered_at",
            (student_id, answer_id, probe_id, label, correct),
        )
    ).fetchone()
    assert row is not None  # noqa: S101 - INSERT ... RETURNING
    assert isinstance(row[1], datetime.datetime)  # noqa: S101
    return int(str(row[0])), row[1]


GAPS = (
    "SELECT g.concept_id, c.name, g.posterior_alpha, g.posterior_beta, g.confirmed_gap, "
    "g.clear_streak, g.total_attempts, g.last_updated FROM student_gap_profiles g "
    "JOIN concept_nodes c USING (concept_id) WHERE g.student_id = %(student)s "
    "AND (%(concepts)s::text[] IS NULL OR g.concept_id = ANY(%(concepts)s)) "
)
EVIDENCE = (
    "SELECT concept_id, event, weight, answer_id, probe_answer_id, alpha_before, beta_before, "
    "alpha_after, beta_after, confirmed_after, recorded_at FROM ("
    " SELECT e.*, row_number() OVER (PARTITION BY concept_id ORDER BY evidence_id DESC) AS n"
    " FROM gap_evidence e WHERE student_id = %(student)s"
    " AND (%(concepts)s::text[] IS NULL OR concept_id = ANY(%(concepts)s))"
    ") recent WHERE n <= %(per_concept)s ORDER BY concept_id, recorded_at DESC, answer_id DESC"
)


def _mean(alpha: object, beta: object) -> float:
    a, b = float(str(alpha)), float(str(beta))
    return a / (a + b)


async def profile(
    conn: Conn, student_id: UUID, concepts: list[str] | None = None, per_concept: int = 5
) -> list[Gap]:
    """The student's gap rows, most likely gap first, each with its latest evidence."""
    params = {"student": student_id, "concepts": concepts, "per_concept": per_concept}
    rows = await (await conn.execute(GAPS, params)).fetchall()
    found = await (await conn.execute(EVIDENCE, params)).fetchall()
    evidence: dict[str, list[Evidence]] = {}
    for e in found:
        evidence.setdefault(str(e[0]), []).append(
            Evidence(
                concept_id=str(e[0]),
                event=str(e[1]),
                weight=float(str(e[2])),
                answer_id=int(str(e[3])),
                probe_answer_id=None if e[4] is None else int(str(e[4])),
                gap_before=_mean(e[5], e[6]),
                gap_after=_mean(e[7], e[8]),
                confirmed_after=bool(e[9]),
                recorded_at=e[10],  # type: ignore[arg-type]  # TIMESTAMPTZ
            )
        )
    out = [
        Gap(
            concept_id=str(r[0]),
            concept_name=str(r[1]),
            profile=gaps.Profile(
                float(str(r[2])), float(str(r[3])), bool(r[4]), int(str(r[5])), int(str(r[6]))
            ),
            last_updated=r[7],  # type: ignore[arg-type]  # TIMESTAMPTZ
            evidence=tuple(evidence.get(str(r[0]), [])),
        )
        for r in rows
    ]
    return sorted(out, key=lambda g: (-g.profile.mean, g.concept_id))
