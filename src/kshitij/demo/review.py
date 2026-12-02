"""Staged items for the Studio before real content exists (B41 decision 3), dev and staging only.

Eight drafts of the kind the pipeline will stage at B25: a wrong option beside the
misconception it is matched to, taken from fixture v2. Seven are complete; one has no
`why_held`, so it cannot be approved as it stands and faculty must edit it (the validator at
work). The kind is registered only in dev and staging, so prod can neither list nor act on it.

The audit trail is append-only (B08), so decided items stay. Seeding submits a fresh pending
item for every draft that has none, which makes it idempotent and makes a reset put every
draft back in the queue.
"""

from typing import Any

from kshitij.content.fixture import FixtureSpec, MisconceptionDiagnosis, read_spec
from kshitij.review.model import Draft, ReviewConflict, ReviewKind
from kshitij.review.queue import ReviewQueue

KIND = "demo_review"
BY = "demo-seed"
# (question, option) pairs from fixture v2; the last is staged without its `why_held`.
PICKS = (
    ("FIX_Q01", "A"),
    ("FIX_Q01", "B"),
    ("FIX_Q02", "A"),
    ("FIX_Q03", "A"),
    ("FIX_Q04", "B"),
    ("FIX_Q06", "A"),
    ("FIX_Q07", "B"),
    ("FIX_Q08", "B"),
)
INCOMPLETE = ("FIX_Q08", "B")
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


def drafts(spec: FixtureSpec | None = None) -> list[Draft]:
    spec = spec or read_spec()
    questions = {q.question_id: q for q in spec.questions}
    misconceptions = {m.misconception_id: m for m in spec.misconceptions}
    out = []
    for question_id, label in PICKS:
        question = questions[question_id]
        option = next(o for o in question.options if o.label == label)
        diagnosis = option.diagnosis
        if not isinstance(diagnosis, MisconceptionDiagnosis):
            raise ValueError(f"{question_id} {label} is not matched to a misconception")
        mis = misconceptions[diagnosis.misconception_id]
        incomplete = (question_id, label) == INCOMPLETE
        out.append(
            Draft(
                kind=KIND,
                subject="Mathematics",
                entity_type="question_option",
                entity_id=f"{question_id}:{label}",
                concept_id=question.concept_id,
                payload={
                    "question_id": question_id,
                    "option_label": label,
                    "misconception_id": mis.misconception_id,
                    "statement": mis.statement,
                    "why_held": "" if incomplete else mis.why_held,
                    "what_you_calculated": diagnosis.what_you_calculated,
                },
                source_ref={
                    "kind": "options",
                    "title": f"{question_id}, option {label} (fixture v2)",
                    "stem": question.text,
                    "options": [{"label": o.label, "text": o.text} for o in question.options],
                    "highlight": label,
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


async def stage(queue: ReviewQueue) -> int:
    """Submit each draft that has no pending item; returns how many were submitted."""
    staged = 0
    for draft in drafts():
        try:
            await queue.submit(draft)
        except ReviewConflict:  # already pending
            continue
        staged += 1
    return staged
