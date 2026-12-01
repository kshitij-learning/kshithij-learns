"""Request and response bodies for practice, answers, chapter tests (§12; B30), probes and
the gap profile (B31).

No body carries an answer key before the answer is marked: questions go out as text and
options only (decision 1), and a chapter test's answers are revealed only once it is
finished (decision 3).
"""

import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, model_validator

from kshitij.content.cards import Card
from kshitij.kernel.models import StrictModel
from kshitij.practice.content import Question
from kshitij.practice.gap_store import Evidence, Gap
from kshitij.practice.store import AnswerRow

Label = Annotated[str, Field(pattern=r"^[A-D]$")]
NUMBER = r"^-?[0-9]{1,12}(\.[0-9]{1,6})?$"


class OptionOut(StrictModel):
    label: str
    text: str


class QuestionOut(StrictModel):
    question_id: str
    concept_id: str
    question_type: Literal["MCQ", "numeric"]
    text: str
    options: list[OptionOut]

    @classmethod
    def of(cls, q: Question) -> "QuestionOut":
        return cls(
            question_id=q.question_id,
            concept_id=q.concept_id,
            question_type=q.question_type,
            text=q.text,
            options=[OptionOut(label=o.label, text=o.text) for o in q.options],
        )


class NextOut(StrictModel):
    question: QuestionOut
    seen_before: bool
    questions_in_topic: int


class AnswerIn(StrictModel):
    question_id: str = Field(min_length=1, max_length=100)
    option_label: Label | None = None
    numeric_answer: str | None = Field(default=None, pattern=NUMBER)
    chapter_test_id: UUID | None = None

    @model_validator(mode="after")
    def _one_answer(self) -> "AnswerIn":
        if (self.option_label is None) == (self.numeric_answer is None):
            raise ValueError("send exactly one of option_label and numeric_answer")
        return self


class AnswerOut(StrictModel):
    answer_id: int
    question_id: str
    chapter_test_id: UUID | None
    option_label: str | None
    numeric_answer: str | None
    # Null while the answer belongs to an unfinished chapter test.
    is_correct: bool | None
    correct_answer: str | None
    card: Card | None
    content_version: str
    answered_at: datetime.datetime

    @classmethod
    def of(cls, row: AnswerRow, q: Question, *, reveal: bool) -> "AnswerOut":
        stored = q.card(row.card_id)
        return cls(
            answer_id=row.answer_id,
            question_id=row.question_id,
            chapter_test_id=row.chapter_test_id,
            option_label=next((o.label for o in q.options if o.option_id == row.option_id), None),
            numeric_answer=row.numeric_answer,
            is_correct=row.is_correct if reveal else None,
            correct_answer=q.key if reveal else None,
            card=stored.card if reveal and stored else None,
            content_version=row.content_version,
            answered_at=row.answered_at,
        )


class ChapterTestIn(StrictModel):
    chapter_id: str = Field(pattern=r"^[A-Z][A-Z0-9_.]{2,80}$")
    size: int = Field(default=10, ge=1, le=30)


class TestQuestionOut(StrictModel):
    position: int
    question: QuestionOut
    answered: bool


class ResultOut(StrictModel):
    total: int
    answered: int
    correct: int


class ChapterTestOut(StrictModel):
    test_id: UUID
    chapter_id: str
    content_version: str
    created_at: datetime.datetime
    finished_at: datetime.datetime | None
    questions: list[TestQuestionOut]
    answers: list[AnswerOut]
    result: ResultOut | None


class ProbeAnswerIn(StrictModel):
    answer_id: int = Field(ge=1)
    option_label: Label


class EvidenceOut(StrictModel):
    event: str
    weight: float
    answer_id: int
    probe_answer_id: int | None
    gap_before: float
    gap_after: float
    confirmed_after: bool
    recorded_at: datetime.datetime

    @classmethod
    def of(cls, e: Evidence) -> "EvidenceOut":
        return cls(
            event=e.event,
            weight=e.weight,
            answer_id=e.answer_id,
            probe_answer_id=e.probe_answer_id,
            gap_before=round(e.gap_before, 4),
            gap_after=round(e.gap_after, 4),
            confirmed_after=e.confirmed_after,
            recorded_at=e.recorded_at,
        )


class GapOut(StrictModel):
    concept_id: str
    concept_name: str
    # alpha / (alpha + beta): how likely a gap is. `observations` is how much evidence is
    # behind it (system confidence, doc 01 §9.1), so 0.6 from 2 answers reads unlike 0.6
    # from 20.
    gap_probability: float
    alpha: float
    beta: float
    observations: float
    confirmed: bool
    attempts: int
    last_updated: datetime.datetime | None
    evidence: list[EvidenceOut]

    @classmethod
    def of(cls, g: Gap) -> "GapOut":
        p = g.profile
        return cls(
            concept_id=g.concept_id,
            concept_name=g.concept_name,
            gap_probability=round(p.mean, 4),
            alpha=p.alpha,
            beta=p.beta,
            observations=p.observations,
            confirmed=p.confirmed,
            attempts=p.attempts,
            last_updated=g.last_updated,
            evidence=[EvidenceOut.of(e) for e in g.evidence],
        )


class GapsOut(StrictModel):
    gaps: list[GapOut]


class ProbeAnswerOut(StrictModel):
    probe_answer_id: int
    probe_id: int
    answer_id: int
    option_label: str
    is_correct: bool
    correct_label: str
    answered_at: datetime.datetime
    gaps: list[GapOut]
