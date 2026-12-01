"""Marking an answer and choosing its card (baseline §3, C3, C4; B30).

A wrong answer always gets a card: the wrong option's card, or the numeric question's card.
A right answer gets none. Numeric answers compare as exact decimals, so 5 and 5.0 match
(decision 5); matching a wrong value to a computed distractor is post-MVP (C3).
"""

from dataclasses import dataclass
from decimal import Decimal

from kshitij.practice.content import Option, Question, StoredCard


class AnswerShapeError(ValueError):
    """The answer does not fit the question (an option for a numeric question, a label the
    question lacks)."""


@dataclass(frozen=True)
class Marked:
    is_correct: bool
    option: Option | None
    numeric_answer: str | None
    card: StoredCard | None


def mark(question: Question, option_label: str | None, numeric_answer: str | None) -> Marked:
    if question.question_type == "numeric":
        if numeric_answer is None:
            raise AnswerShapeError(f"{question.question_id} is numeric: send numeric_answer")
        correct = Decimal(numeric_answer) == Decimal(question.correct_answer)
        return Marked(correct, None, numeric_answer, None if correct else question.cards[None])
    if option_label is None:
        raise AnswerShapeError(f"{question.question_id} is multiple choice: send option_label")
    option = question.option(option_label)
    if option is None:
        raise AnswerShapeError(f"{question.question_id} has no option {option_label}")
    card = None if option.is_correct else question.cards[option.option_id]
    return Marked(option.is_correct, option, None, card)
