"""Published content as the runtime serves it (baseline §4.2; B30).

A question, its options and its cards in one content version are read once and kept in
process. A published version never changes (B29 decision 4), so an entry never goes stale; a
new version is a new key. The hot path is then a dictionary lookup, not a join (C1).

A question is *covered* in a version when every wrong option has a card there, or, for a
numeric question, the version has its numeric card. Only covered questions are served, in
practice and in chapter tests, so a wrong answer always gets a card (B30 decision 4).
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from psycopg import AsyncConnection

from kshitij.content.cards import (
    ConceptFallbackCard,
    ExecutionSlipCard,
    MisconceptionCard,
    parse_card,
)

AnyCard = MisconceptionCard | ExecutionSlipCard | ConceptFallbackCard
Conn = AsyncConnection[tuple[object, ...]]

# Under one chapter of the concept graph, every question that has at least one card in the
# version; coverage is then decided on the loaded question, in one place.
SUBTREE_QUESTIONS = """
WITH RECURSIVE sub AS (
  SELECT concept_id FROM concept_nodes WHERE concept_id = %(concept)s
  UNION ALL
  SELECT c.concept_id FROM concept_nodes c JOIN sub ON c.parent_id = sub.concept_id
)
SELECT q.question_id FROM questions q
WHERE q.primary_concept_id IN (SELECT concept_id FROM sub)
  AND EXISTS (SELECT 1 FROM diagnostic_cards d
              WHERE d.content_version = %(version)s AND d.question_id = q.question_id)
ORDER BY q.order_in_paper, q.question_id
"""


@dataclass(frozen=True)
class Option:
    option_id: int
    label: str
    text: str
    is_correct: bool


@dataclass(frozen=True)
class StoredCard:
    card_id: UUID
    card: AnyCard


@dataclass(frozen=True)
class Question:
    question_id: str
    concept_id: str
    question_type: Literal["MCQ", "numeric"]
    text: str
    correct_answer: str
    options: tuple[Option, ...]
    # By option id; the numeric question's card is under None.
    cards: dict[int | None, StoredCard] = field(hash=False)

    @property
    def covered(self) -> bool:
        if self.question_type == "numeric":
            return None in self.cards
        return bool(self.options) and all(
            o.option_id in self.cards for o in self.options if not o.is_correct
        )

    @property
    def key(self) -> str:
        """The correct option's label, or the numeric value."""
        return next((o.label for o in self.options if o.is_correct), self.correct_answer)

    def option(self, label: str) -> Option | None:
        return next((o for o in self.options if o.label == label), None)

    def card(self, card_id: UUID | None) -> StoredCard | None:
        return next((c for c in self.cards.values() if c.card_id == card_id), None)


class ContentCache:
    """Per-process cache of published content, keyed by content version."""

    def __init__(self, max_questions: int = 20_000) -> None:
        self.max_questions = max_questions
        self._questions: dict[tuple[str, str], Question] = {}
        self._subtrees: dict[tuple[str, str], tuple[str, ...]] = {}
        self._links: dict[tuple[str, str], list[str]] = {}
        self._served: dict[str, dict[str, Question]] = {}

    async def question(
        self, conn: Conn, version: str, question_id: str
    ) -> tuple[Question | None, bool]:
        """The question as served in `version` (None if it has no cards there), and whether
        the cache answered."""
        cached = self._questions.get((version, question_id))
        if cached is not None:
            return cached, True
        loaded = await self._load(conn, version, [question_id])
        return loaded.get(question_id), False

    async def covered(
        self, conn: Conn, version: str, concept_id: str
    ) -> tuple[Question, ...] | None:
        """The covered questions under `concept_id`, in paper order; None for an unknown
        concept."""
        ids = self._subtrees.get((version, concept_id))
        if ids is None:
            exists = await (
                await conn.execute(
                    "SELECT 1 FROM concept_nodes WHERE concept_id = %s", (concept_id,)
                )
            ).fetchone()
            if exists is None:
                return None
            rows = await (
                await conn.execute(SUBTREE_QUESTIONS, {"concept": concept_id, "version": version})
            ).fetchall()
            ids = tuple(str(r[0]) for r in rows)
            self._subtrees[(version, concept_id)] = ids
        missing = [i for i in ids if (version, i) not in self._questions]
        if missing:
            await self._load(conn, version, missing)
        questions = (self._questions.get((version, i)) for i in ids)
        return tuple(q for q in questions if q is not None and q.covered)

    async def served(self, conn: Conn, version: str) -> tuple[Question, ...]:
        """Every covered question in `version`, loaded once per version (B42 topics)."""
        cached = self._served.get(version)
        if cached is None:
            rows = await (
                await conn.execute(
                    "SELECT DISTINCT question_id FROM diagnostic_cards WHERE content_version = %s",
                    (version,),
                )
            ).fetchall()
            loaded = await self._load(conn, version, [str(r[0]) for r in rows])
            cached = {i: q for i, q in sorted(loaded.items()) if q.covered}
            self._served[version] = cached
        return tuple(cached.values())

    async def find(
        self, conn: Conn, versions: Sequence[str], question_id: str
    ) -> tuple[str, Question, bool] | None:
        """The live version that serves this question, the question as it is there, and whether
        the cache answered; None when no live version covers it (B48)."""
        hit = True
        for version in versions:
            hit = hit and version in self._served
            await self.served(conn, version)
            question = self._served[version].get(question_id)
            if question is not None:
                return version, question, hit
        return None

    async def covered_in(
        self, conn: Conn, versions: Sequence[str], concept_id: str
    ) -> list[tuple[str, Question]] | None:
        """The covered questions under `concept_id` across the live versions, each with its
        version; None for an unknown concept. A question two versions hold (it moved between
        chapters) counts once, in the version `find` gives (B48)."""
        found: dict[str, tuple[str, Question]] = {}
        for version in versions:
            questions = await self.covered(conn, version, concept_id)
            if questions is None:
                return None
            for q in questions:
                home = await self.find(conn, versions, q.question_id)
                if home is not None and home[0] == version:
                    found[q.question_id] = (version, q)
        return list(found.values())

    async def links(self, conn: Conn, version: str, misconception_id: str) -> list[str]:
        """The concepts a misconception belongs to (doc 15 §5.1a), as served in `version`."""
        cached = self._links.get((version, misconception_id))
        if cached is None:
            rows = await (
                await conn.execute(
                    "SELECT concept_id FROM misconception_concept_links "
                    "WHERE misconception_id = %s ORDER BY concept_id",
                    (misconception_id,),
                )
            ).fetchall()
            cached = [str(r[0]) for r in rows]
            self._links[(version, misconception_id)] = cached
        return cached

    async def _load(self, conn: Conn, version: str, ids: list[str]) -> dict[str, Question]:
        questions = await (
            await conn.execute(
                "SELECT question_id, primary_concept_id, question_type, question_text, "
                "correct_answer FROM questions WHERE question_id = ANY(%s)",
                (ids,),
            )
        ).fetchall()
        options = await (
            await conn.execute(
                "SELECT question_id, option_id, option_label, option_text, is_correct "
                "FROM question_options WHERE question_id = ANY(%s) ORDER BY option_label",
                (ids,),
            )
        ).fetchall()
        cards = await (
            await conn.execute(
                "SELECT question_id, option_id, card_id, card FROM diagnostic_cards "
                "WHERE content_version = %s AND question_id = ANY(%s)",
                (version, ids),
            )
        ).fetchall()
        by_option, by_card = _grouped(options), _grouped(cards)
        loaded = {
            str(q[0]): _question(q, by_option.get(q[0], []), by_card[q[0]])
            for q in questions
            if q[0] in by_card
        }
        if len(self._questions) + len(loaded) > self.max_questions:
            self._questions.clear()  # versions are few and small; a refill is cheap
            self._links.clear()
            self._served.clear()
        self._questions.update({(version, qid): q for qid, q in loaded.items()})
        return loaded


def _grouped(rows: Iterable[tuple[object, ...]]) -> dict[object, list[tuple[object, ...]]]:
    """Rows by their first column (the question id)."""
    groups: dict[object, list[tuple[object, ...]]] = {}
    for row in rows:
        groups.setdefault(row[0], []).append(row)
    return groups


def _question(
    row: tuple[object, ...], options: list[tuple[object, ...]], cards: list[tuple[object, ...]]
) -> Question:
    kind: Literal["MCQ", "numeric"] = "numeric" if row[2] == "numeric" else "MCQ"
    return Question(
        question_id=str(row[0]),
        concept_id=str(row[1]),
        question_type=kind,
        text=str(row[3]),
        correct_answer=str(row[4]),
        options=tuple(Option(int(str(o[1])), str(o[2]), str(o[3]), bool(o[4])) for o in options),
        cards={
            (None if c[1] is None else int(str(c[1]))): StoredCard(
                c[2] if isinstance(c[2], UUID) else UUID(str(c[2])), parse_card(c[3])
            )
            for c in cards
        },
    )
