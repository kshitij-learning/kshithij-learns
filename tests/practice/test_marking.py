"""Coverage and marking rules without a database (B30 decisions 4 and 5)."""

from typing import Any
from uuid import uuid4

import pytest

from kshitij.content import fixture
from kshitij.practice.content import ContentCache, Option, Question, StoredCard
from kshitij.practice.marking import AnswerShapeError, mark


def a_card() -> StoredCard:
    built = fixture.check(fixture.read_spec())[0]
    return StoredCard(uuid4(), built.card)


def mcq(cards: dict[int | None, StoredCard]) -> Question:
    options = (
        Option(1, "A", "one", False),
        Option(2, "B", "two", True),
        Option(3, "C", "x", False),
    )
    return Question("Q1", "C1", "MCQ", "text", "B", options, cards)


def test_a_question_is_covered_only_when_every_wrong_option_has_a_card() -> None:
    card = a_card()

    assert mcq({1: card, 3: card}).covered
    assert not mcq({1: card}).covered
    assert not Question("Q2", "C1", "MCQ", "text", "A", (), {}).covered
    assert Question("Q3", "C1", "numeric", "text", "5", (), {None: card}).covered
    assert not Question("Q4", "C1", "numeric", "text", "5", (), {}).covered


def test_marking() -> None:
    card = a_card()
    question = mcq({1: card, 3: card})
    numeric = Question("Q3", "C1", "numeric", "text", "-2.5", (), {None: card})

    assert mark(question, "B", None).card is None
    assert mark(question, "A", None).card == card
    assert mark(numeric, None, "-2.50").is_correct
    assert mark(numeric, None, "2.5").card == card
    assert question.key == "B"
    assert numeric.key == "-2.5"
    for args in (("D", None), (None, "1")):
        with pytest.raises(AnswerShapeError):
            mark(question, *args)
    with pytest.raises(AnswerShapeError):
        mark(numeric, "A", None)


class FakeConn:
    """Answers the three loading queries for one question."""

    def __init__(self, card: StoredCard) -> None:
        self.card = card

    async def execute(self, sql: str, args: Any) -> "FakeConn":
        ids = args[-1]
        if sql.startswith("SELECT question_id, primary_concept_id"):
            self.rows: list[tuple[Any, ...]] = [(i, "C1", "numeric", "t", "1") for i in ids]
        elif "question_options" in sql:
            self.rows = []
        else:
            card = self.card.card.model_dump(mode="json")
            self.rows = [(i, None, str(self.card.card_id), card) for i in ids]
        return self

    async def fetchall(self) -> list[tuple[Any, ...]]:
        return self.rows


async def test_the_cache_answers_repeats_and_starts_over_when_full() -> None:
    cache = ContentCache(max_questions=2)
    conn: Any = FakeConn(a_card())

    first, hit = await cache.question(conn, "v1", "Q1")
    again, hit_again = await cache.question(conn, "v1", "Q1")
    await cache.question(conn, "v1", "Q2")
    await cache.question(conn, "v1", "Q3")

    assert first is again
    assert (hit, hit_again) == (False, True)
    assert set(cache._questions) == {("v1", "Q3")}
