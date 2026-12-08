"""NTA answer keys (baseline §15.5 B13; doc 05 S4).

A key is a list of `{nta_question_id, answer}`: for an MCQ the correct option's NTA id (two
or more ids, comma separated, when NTA accepts several after challenges), for a numeric
question the number (two or more, comma separated, when NTA accepted either), or `DROP`
for a question NTA dropped. Every upload is kept as a new version; the newest is joined.
The join is deterministic, on the NTA ids in the paper's layout (B11), never on question
text or position.

The report covers every question of the paper: matched, not in the key (reported, never
ignored), ids the paper does not have, answers that are not one of the question's options or
not a number, dropped questions, and what changed from the previous version.

Questions exist only once faculty approve a transcribed subject (B12), so the join writes
the questions approved so far, and approval joins each subject as it is written. Until a
question is joined its `answer_status` stays `pending`, and L5 mining must not use it.
"""

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any

from kshitij.llm.ledger import Pool
from kshitij.papers.intake import Intake
from kshitij.review.model import Conn

DROP = "DROP"
NUMBER = re.compile(r"^-?\d+(\.\d+)?$")
LABELS = "ABCDEF"


class AnswerKeyError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code = status, code


@dataclass(frozen=True)
class LayoutQuestion:
    number: int
    source_question_id: str
    question_type: str  # MCQ | SA
    option_ids: list[str]


@dataclass
class KeyReport:
    paper_id: str
    version: int
    source: str
    matched: list[int] = field(default_factory=list)  # question numbers with a valid answer
    missing: list[int] = field(default_factory=list)  # questions the key does not cover
    foreign: list[str] = field(default_factory=list)  # ids the paper does not have
    invalid: list[dict[str, str]] = field(default_factory=list)
    dropped: list[int] = field(default_factory=list)
    changed: list[dict[str, Any]] = field(default_factory=list)  # from the previous version
    joined: int = 0  # approved questions written now
    awaiting: list[int] = field(default_factory=list)  # keyed, not yet approved (B12)


def entries_sha256(entries: list[dict[str, str]]) -> str:
    canonical = sorted((e["nta_question_id"].strip(), e["answer"].strip()) for e in entries)
    return hashlib.sha256(json.dumps(canonical).encode()).hexdigest()


def read_answers(
    layout: list[LayoutQuestion], entries: list[dict[str, str]]
) -> tuple[dict[str, str], KeyReport]:
    """Each layout question's answer from the key (`{nta id: answer}`, cleaned), and the
    report's matched / missing / foreign / invalid / dropped lists. Version and source are
    filled in by the caller."""
    report = KeyReport("", 0, "")
    by_id = {q.source_question_id: q for q in layout}
    seen: dict[str, int] = {}
    answers: dict[str, str] = {}
    for e in entries:
        qid, answer = e["nta_question_id"].strip(), e["answer"].strip()
        seen[qid] = seen.get(qid, 0) + 1
        q = by_id.get(qid)
        if q is None:
            report.foreign.append(qid)
            continue
        reason = _invalid(q, answer)
        if reason:
            report.invalid.append({"nta_question_id": qid, "answer": answer, "reason": reason})
            continue
        answers[qid] = DROP if answer.upper() == DROP else _clean(q, answer)
    for qid, count in seen.items():
        if count > 1 and qid in by_id:
            answers.pop(qid, None)
            report.invalid.append(
                {"nta_question_id": qid, "answer": "", "reason": f"appears {count} times"}
            )
    for q in layout:
        got = answers.get(q.source_question_id)
        if got is None:
            if not any(i["nta_question_id"] == q.source_question_id for i in report.invalid):
                report.missing.append(q.number)
        elif got == DROP:
            report.dropped.append(q.number)
        else:
            report.matched.append(q.number)
    return answers, report


def _invalid(q: LayoutQuestion, answer: str) -> str:
    if not answer:
        return "the answer is empty"
    if answer.upper() == DROP:
        return ""
    if q.question_type == "MCQ":
        picked = [a.strip() for a in answer.split(",")]
        wrong = [a for a in picked if a not in q.option_ids]
        return f"not an option id of this question: {', '.join(wrong)}" if wrong else ""
    values = [a.strip() for a in answer.split(",")]  # several when NTA accepted either
    if all(NUMBER.match(v) for v in values):
        return ""
    return "a numeric question's answer must be a number"


def _clean(q: LayoutQuestion, answer: str) -> str:
    if q.question_type == "MCQ":
        picked = {a.strip() for a in answer.split(",")}
        return ",".join(o for o in q.option_ids if o in picked)  # in option order
    return ",".join(a.strip() for a in answer.split(","))


def labels_of(q: LayoutQuestion, answer: str) -> str:
    """The A-D label(s) an MCQ answer names, e.g. 'B' or 'A,C'; a numeric answer as is."""
    if q.question_type != "MCQ":
        return answer
    picked = set(answer.split(","))
    return ",".join(LABELS[i] for i, o in enumerate(q.option_ids) if o in picked)


class AnswerKeys:
    def __init__(self, pool: Pool, intake: Intake) -> None:
        self.pool = pool
        self.intake = intake

    async def upload(
        self, paper_id: str, source: str, entries: list[dict[str, str]], by: str
    ) -> KeyReport:
        """Store the key as the paper's next version, join it, and report. The same entries
        again are refused (409) rather than stored twice."""
        paper = await self.intake.get(paper_id)
        if paper.state != "valid":
            raise AnswerKeyError(
                409, "not_valid", f"paper {paper_id} is {paper.state}; a key joins a valid paper"
            )
        if not entries:
            raise AnswerKeyError(422, "empty_key", "the key has no entries")
        sha = entries_sha256(entries)
        async with self.pool.connection() as conn, conn.transaction():
            found = await (
                await conn.execute(
                    "SELECT version FROM answer_keys WHERE paper_id = %s AND sha256 = %s",
                    (paper_id, sha),
                )
            ).fetchone()
            if found:
                raise AnswerKeyError(
                    409, "same_key", f"this key is already version {found[0]} of {paper_id}"
                )
            row = await (
                await conn.execute(
                    "SELECT coalesce(max(version), 0) + 1 FROM answer_keys WHERE paper_id = %s",
                    (paper_id,),
                )
            ).fetchone()
            version = int(row[0]) if row else 1
            await conn.execute(
                "INSERT INTO answer_keys (paper_id, version, source, sha256, entries, "
                "uploaded_by) VALUES (%s, %s, %s, %s, %s, %s)",
                (paper_id, version, source, sha, json.dumps(entries), by),
            )
            stored = await report(conn, paper_id, join_now=True)
            assert stored is not None  # noqa: S101 - a key was just stored
            return stored

    async def current(self, paper_id: str) -> KeyReport | None:
        await self.intake.get(paper_id)  # 404 for an unknown paper
        async with self.pool.connection() as conn:
            return await report(conn, paper_id, join_now=False)


async def layout_of(conn: Conn, paper_id: str) -> list[LayoutQuestion]:
    rows = await (
        await conn.execute(
            "SELECT q.number, q.source_question_id, q.question_type, "
            "coalesce(array_agg(o.source_option_id ORDER BY o.option_index) "
            "FILTER (WHERE o.source_option_id IS NOT NULL), '{}') "
            "FROM paper_questions q LEFT JOIN paper_question_options o USING (paper_id, position) "
            "WHERE q.paper_id = %s GROUP BY q.paper_id, q.position ORDER BY q.number",
            (paper_id,),
        )
    ).fetchall()
    return [LayoutQuestion(int(r[0]), str(r[1]), str(r[2]), list(r[3])) for r in rows]


async def _keys(conn: Conn, paper_id: str) -> list[tuple[int, str, list[dict[str, str]]]]:
    rows = await (
        await conn.execute(
            "SELECT version, source, entries FROM answer_keys WHERE paper_id = %s "
            "ORDER BY version DESC LIMIT 2",
            (paper_id,),
        )
    ).fetchall()
    return [(int(r[0]), str(r[1]), list(r[2])) for r in rows]


async def report(conn: Conn, paper_id: str, join_now: bool) -> KeyReport | None:
    """The current key's report; with `join_now`, its answers are written to the paper's
    approved questions first. None when the paper has no key."""
    keys = await _keys(conn, paper_id)
    if not keys:
        return None
    layout = await layout_of(conn, paper_id)
    version, source, entries = keys[0]
    answers, out = read_answers(layout, entries)
    out.paper_id, out.version, out.source = paper_id, version, source
    if len(keys) > 1:
        before, _ = read_answers(layout, keys[1][2])
        out.changed = [
            {
                "number": q.number,
                "before": before.get(q.source_question_id),
                "after": answers.get(q.source_question_id),
            }
            for q in layout
            if before.get(q.source_question_id) != answers.get(q.source_question_id)
        ]
    if join_now:
        out.joined = await join(conn, paper_id)
    approved = await _approved(conn, paper_id)
    out.awaiting = [n for n in out.matched if n not in approved]
    return out


async def _approved(conn: Conn, paper_id: str) -> set[int]:
    rows = await (
        await conn.execute("SELECT order_in_paper FROM questions WHERE paper_id = %s", (paper_id,))
    ).fetchall()
    return {int(r[0]) for r in rows}


async def join(conn: Conn, paper_id: str, subject: str | None = None) -> int:
    """Write the current key's answers to the paper's approved questions (of `subject`, if
    given): MCQ options get `is_correct` and the question its label(s); a numeric question
    its number; `answer_status = 'nta_key'` and the key's version. A question the key does
    not cover (or dropped) goes back to `pending`. Returns the questions written."""
    keys = await _keys(conn, paper_id)
    if not keys:
        return 0
    layout = await layout_of(conn, paper_id)
    answers, _ = read_answers(layout, keys[0][2])
    version = keys[0][0]
    rows = await (
        await conn.execute(
            "SELECT question_id, source_question_id FROM questions WHERE paper_id = %s "
            "AND (%s::text IS NULL OR subject = %s)",
            (paper_id, subject, subject),
        )
    ).fetchall()
    by_id = {q.source_question_id: q for q in layout}
    for question_id, source_id in rows:
        q = by_id.get(str(source_id))
        answer = answers.get(str(source_id))
        keyed = q is not None and answer is not None and answer != DROP
        await conn.execute(
            "UPDATE questions SET correct_answer = %s, answer_status = %s, "
            "answer_key_version = %s, updated_at = now() WHERE question_id = %s",
            (
                labels_of(q, answer) if keyed and q and answer else None,
                "nta_key" if keyed else "pending",
                version if keyed else None,
                question_id,
            ),
        )
        picked = (
            set(answer.split(",")) if keyed and answer and q and q.question_type == "MCQ" else set()
        )
        await conn.execute(
            "UPDATE question_options SET is_correct = CASE WHEN %s THEN "
            "source_option_id = ANY(%s) ELSE NULL END WHERE question_id = %s",
            (bool(picked), list(picked), question_id),
        )
    return len(rows)
