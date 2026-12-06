"""Faculty review of low-confidence mappings (B15): the `concept_map` kind.

The item lists one paper's questions whose mapping fell below REVIEW_BELOW. Faculty approve
as is, or edit each question's `concept_id` (and `supporting`) to any concept of the locked
manifest. Approval applies every question with a concept (`concept_signal` stays what found
it; confidence becomes 1, a faculty decision), records an applied `concept_mappings` row,
and refreshes the paper's L2 rows and the subject's `co_tested_with` edges. A rejection
applies nothing; the questions can be mapped again with `remap`.
"""

import json
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from kshitij.mapping.mapper import KIND, apply, co_tested, frequency
from kshitij.review.model import Conn, Item, ReviewError, ReviewKind


class ReviewedQuestion(BaseModel):
    question_id: str
    concept_id: str | None
    confidence: float = Field(ge=0, le=1)
    signal: str
    reason: str = ""
    candidates: list[str] = []
    supporting: list[str] = []


class MappingDraft(BaseModel):
    paper_id: str
    subject: str
    questions: list[ReviewedQuestion] = Field(min_length=1)


def validate(payload: dict[str, Any]) -> list[str]:
    try:
        draft = MappingDraft.model_validate(payload)
    except ValidationError as exc:
        return [" ".join(str(exc).split())]
    return [
        f"questions[{i}]: the primary concept cannot also be supporting"
        for i, q in enumerate(draft.questions)
        if q.concept_id and q.concept_id in q.supporting
    ]


async def apply_mapping(conn: Conn, item: Item) -> None:
    if item.state == "rejected" or item.final is None:
        return
    draft = MappingDraft.model_validate(item.final)
    rows = await (
        await conn.execute(
            "SELECT concept_id FROM node_manifest WHERE subject = %s", (draft.subject,)
        )
    ).fetchall()
    locked = {str(r[0]) for r in rows}
    named = {c for q in draft.questions for c in [q.concept_id, *q.supporting] if c}
    unknown = sorted(named - locked)
    if unknown:
        raise ReviewError(f"not in the locked {draft.subject} manifest: {', '.join(unknown)}")
    for q in draft.questions:
        if q.concept_id is None:
            continue
        supporting = [{"concept_id": c, "confidence": 1.0} for c in q.supporting]
        await apply(conn, q.question_id, q.concept_id, 1.0, q.signal, supporting)
        await conn.execute(
            "INSERT INTO concept_mappings (question_id, run_id, signal, concept_id, confidence, "
            "candidates, supporting, reason, status) "
            "VALUES (%s, %s, %s, %s, 1, %s, %s, %s, 'applied')",
            (
                q.question_id,
                f"review:{item.item_id}",
                q.signal,
                q.concept_id,
                json.dumps([{"concept_id": c} for c in q.candidates]),
                json.dumps(supporting),
                f"faculty: user:{item.decided_by}",
            ),
        )
    await frequency(conn, draft.paper_id, draft.subject)
    await co_tested(conn, draft.subject)


MAPPING_KINDS = {KIND: ReviewKind(KIND, validate, apply_mapping)}
