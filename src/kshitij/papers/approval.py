"""Faculty review of a transcribed subject (B12): the `paper_subject` kind's checks, and what
approval writes. Approval writes `questions`, `question_options`, `question_assets` and
`source.question_text_raw` as `approved`; students see none of it until a content release
publishes it (B25). A rejection writes nothing, so the subject can be transcribed again.
"""

import json
from typing import Any

from kshitij.papers.keys import join
from kshitij.papers.transcriber import KIND, entity, question_id
from kshitij.papers.transcript import QuestionOut, SubjectDraft, draft_rules
from kshitij.review.model import Conn, Item, ReviewError, ReviewKind


def validate(payload: dict[str, Any]) -> list[str]:
    try:
        data = SubjectDraft.model_validate(payload).model_dump(mode="json")
    except ValueError as exc:
        return [" ".join(str(exc).split())]
    return [v.text() for v in draft_rules(data)]


async def apply_subject(conn: Conn, item: Item) -> None:
    """Faculty approved or edited a subject: its questions are written as `approved`, with
    their options (NTA ids kept for the answer key, B13), diagrams and verbatim source. A
    rejection writes nothing; the subject can be transcribed again."""
    if item.state == "rejected" or item.final is None:
        return
    draft = SubjectDraft.model_validate(item.final)
    if entity(draft.paper_id, draft.subject) != item.entity_id:
        raise ReviewError(
            f"the draft is for {draft.paper_id}:{draft.subject}, not {item.entity_id}"
        )
    await _check_layout(conn, draft)
    paper = await (
        await conn.execute("SELECT exam_type FROM papers WHERE paper_id = %s", (draft.paper_id,))
    ).fetchone()
    assert paper is not None  # noqa: S101 - the layout check read this paper
    flagged = {str(f.get("field")) for f in item.flags if isinstance(f, dict)}
    for q in draft.questions:
        needs_review = q.uncertain or q.has_diagram or f"questions[{q.number}]" in flagged
        await _write(conn, draft, q, str(paper[0]), needs_review, f"user:{item.decided_by}")
    await join(conn, draft.paper_id, draft.subject)  # the paper's answer key, if any (B13)


async def _check_layout(conn: Conn, draft: SubjectDraft) -> None:
    """The draft still names the paper's questions, NTA ids and option ids, so an edit can
    change text but never which question it is."""
    layout = await (
        await conn.execute(
            "SELECT q.number, q.source_question_id, q.question_type, "
            "coalesce(array_agg(o.source_option_id ORDER BY o.option_index) "
            "FILTER (WHERE o.source_option_id IS NOT NULL), '{}') "
            "FROM paper_questions q LEFT JOIN paper_question_options o USING (paper_id, position) "
            "WHERE q.paper_id = %s AND q.subject = %s GROUP BY q.paper_id, q.position "
            "ORDER BY q.number",
            (draft.paper_id, draft.subject),
        )
    ).fetchall()
    expected = [(r[0], r[1], r[2], list(r[3])) for r in layout]
    got = [
        (q.number, q.source_question_id, q.question_type, [o.source_option_id for o in q.options])
        for q in sorted(draft.questions, key=lambda q: q.number)
    ]
    if got != expected:
        raise ReviewError("the questions, NTA ids or option ids no longer match the paper's layout")


async def _write(
    conn: Conn, draft: SubjectDraft, q: QuestionOut, exam_type: str, needs_review: bool, by: str
) -> None:
    """One question, its options, assets and verbatim source; a re-approval replaces them."""
    qid = question_id(draft.paper_id, q.number)
    await conn.execute(
        "INSERT INTO questions (question_id, paper_id, exam_type, subject, question_text, "
        "question_type, order_in_paper, section, source_question_id, needs_review, status, "
        "transcribed_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'approved', %s) "
        "ON CONFLICT (question_id) DO UPDATE SET question_text = excluded.question_text, "
        "needs_review = excluded.needs_review, status = 'approved', "
        "transcribed_by = excluded.transcribed_by, updated_at = now()",
        (
            qid,
            draft.paper_id,
            exam_type,
            draft.subject,
            q.question_text,
            "MCQ" if q.question_type == "MCQ" else "numeric",
            q.number,
            q.section,
            q.source_question_id,
            needs_review,
            by,
        ),
    )
    await conn.execute("DELETE FROM question_options WHERE question_id = %s", (qid,))
    for position, o in enumerate(q.options, 1):
        await conn.execute(
            "INSERT INTO question_options (question_id, option_label, option_text, "
            "source_option_id, position) VALUES (%s, %s, %s, %s, %s)",
            (qid, o.label, o.text, o.source_option_id, position),
        )
    await conn.execute("DELETE FROM question_assets WHERE question_id = %s", (qid,))
    for d in q.diagrams:
        await conn.execute(
            "INSERT INTO question_assets (question_id, kind, storage_uri, page, note, box) "
            "VALUES (%s, 'diagram', %s, %s, %s, %s)",
            (qid, d.uri, d.page, q.diagram_note or None, json.dumps(d.box)),
        )
    await conn.execute(
        "INSERT INTO question_assets (question_id, kind, storage_uri, page) "
        "SELECT %s, 'page_image', storage_uri, page FROM paper_pages "
        "WHERE paper_id = %s AND page = %s",
        (qid, draft.paper_id, q.page),
    )
    options = [{"label": o.label, "text": o.text} for o in q.options]
    await conn.execute(
        "INSERT INTO source.question_text_raw (question_id, paper_id, number, text, options, "
        "approved_by) VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (question_id) DO UPDATE "
        "SET text = excluded.text, options = excluded.options, "
        "approved_by = excluded.approved_by, approved_at = now()",
        (qid, draft.paper_id, q.number, q.question_text, json.dumps(options), by),
    )


PAPER_KINDS = {KIND: ReviewKind(KIND, validate, apply_subject)}
