"""Staged items for the Studio demo (B41 decision 3), dev and staging only.

Eight drafts of the option-match kind: a wrong option beside the misconception it is matched
to, taken from the pinned content version's misconception cards (the first eight options by
question id and label, so the same every time for a version; the fixture once, real content
since the B25 switch-over). Seven are complete; the last has no `why_held`, so it cannot be
approved as it stands and faculty must edit it (the validator at work). The kind is
registered only in dev and staging, so prod can neither list nor act on it.

The audit trail is append-only (B08), so decided items stay. Seeding submits a fresh pending
item for every draft that has none, which makes it idempotent and makes a reset put every
draft back in the queue.
"""

from typing import Any

from kshitij.review.model import Draft, ReviewConflict, ReviewKind
from kshitij.review.queue import ReviewQueue

KIND = "demo_review"
BY = "demo-seed"
DRAFTS = 8  # the last one is staged without its `why_held`
REQUIRED = ("question_id", "option_label", "misconception_id", "statement", "why_held")


def validate(payload: dict[str, Any]) -> list[str]:
    errors = [
        f"{name}: a non-empty string is required"
        for name in REQUIRED
        if not isinstance(payload.get(name), str) or not str(payload[name]).strip()
    ]
    statement, why = payload.get("statement"), payload.get("why_held")
    if isinstance(why, str) and why.strip() and why.strip() == str(statement).strip():
        errors.append("why_held: must not restate the statement")
    return errors


DEMO_KINDS = {KIND: ReviewKind(KIND, validate)}


PICKS = """
SELECT c.question_id, o.option_label, c.misconception_id, m.statement,
       c.card->>'why_it_felt_right', c.card->>'what_you_calculated', q.question_text,
       q.primary_concept_id
FROM diagnostic_cards c
JOIN question_options o USING (option_id)
JOIN questions q ON q.question_id = c.question_id
JOIN misconceptions m ON m.misconception_id = c.misconception_id
WHERE c.content_version = %s AND c.card_type = 'misconception'
ORDER BY c.question_id COLLATE "C", o.option_label COLLATE "C"
LIMIT %s
"""


async def drafts(queue: ReviewQueue, version: str) -> list[Draft]:
    async with queue.pool.connection() as conn:
        picks = await (await conn.execute(PICKS, (version, DRAFTS))).fetchall()
        options = await (
            await conn.execute(
                "SELECT question_id, option_label, option_text FROM question_options "
                "WHERE question_id = ANY(%s) ORDER BY option_label",
                ([str(p[0]) for p in picks],),
            )
        ).fetchall()
    out = []
    for n, (question_id, label, mid, statement, why, calculated, text, concept) in enumerate(picks):
        incomplete = n == len(picks) - 1
        out.append(
            Draft(
                kind=KIND,
                subject="Mathematics",
                entity_type="question_option",
                entity_id=f"{question_id}:{label}",
                concept_id=str(concept),
                payload={
                    "question_id": str(question_id),
                    "option_label": str(label),
                    "misconception_id": str(mid),
                    "statement": str(statement),
                    "why_held": "" if incomplete else str(why or ""),
                    "what_you_calculated": str(calculated or ""),
                },
                source_ref={
                    "kind": "options",
                    "title": f"{question_id}, option {label} ({version})",
                    "stem": str(text),
                    "options": [
                        {"label": str(o[1]), "text": str(o[2])}
                        for o in options
                        if o[0] == question_id
                    ],
                    "highlight": str(label),
                },
                flags=(
                    (
                        {
                            "code": "why_held_missing",
                            "message": "The draft has no why_held; add one before approving.",
                        },
                    )
                    if incomplete
                    else ()
                ),
                submitted_by=BY,
            )
        )
    return out


async def stage(queue: ReviewQueue, version: str) -> int:
    """Submit each draft that has no pending item; returns how many were submitted."""
    staged = 0
    for draft in await drafts(queue, version):
        try:
            await queue.submit(draft)
        except ReviewConflict:  # already pending
            continue
        staged += 1
    return staged
