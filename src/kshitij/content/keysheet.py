"""The key sheet of a content version (B25 switch-over): for every question the version serves,
its concept, its key, what each option's card is and the card's id (the entity
`explain` starts from, v0.48). Read only.

The e2e tests need to know which option is right and which one shows a
misconception. For the fixture that came from the fixture file; for real content it lives only
in the database, so this prints it in the fixture file's shape (`questions[].options[]
.diagnosis.type`), and the tests read the printed sheet, committed beside them.

`python -m kshitij.content.keysheet VERSION` prints one JSON line (the kshitij-db-admin job
runs it, so it reaches the job's log).
"""

import argparse
import asyncio
import json
import os
from typing import Any

from psycopg import AsyncConnection

from kshitij.content.cards import MisconceptionCard
from kshitij.practice.content import Conn, ContentCache, Question

# Each concept's name, and the chapter (level 2) above it with its name.
CHAPTERS = """
WITH RECURSIVE up AS (
  SELECT concept_id AS start, concept_id, parent_id, level FROM concept_nodes
  WHERE concept_id = ANY(%s)
  UNION ALL
  SELECT up.start, c.concept_id, c.parent_id, c.level
  FROM concept_nodes c JOIN up ON c.concept_id = up.parent_id
)
SELECT n.concept_id, n.name, ch.concept_id, ch.name
FROM concept_nodes n
JOIN up ON up.start = n.concept_id AND up.level = 2
JOIN concept_nodes ch ON ch.concept_id = up.concept_id
"""


def _entry(
    question: Question, concept_name: str, chapter_id: str, chapter_name: str
) -> dict[str, Any]:
    options = []
    for option in question.options:
        stored = question.cards.get(option.option_id)
        entry: dict[str, Any] = {"label": option.label, "is_correct": option.is_correct}
        if stored is not None:
            card = stored.card
            diagnosis: dict[str, Any] = {"type": card.card_type}
            if isinstance(card, MisconceptionCard):
                diagnosis["misconception_id"] = card.misconception_id
            elif card.card_type == "concept_fallback":
                diagnosis["type"] = "unmapped"
            entry["diagnosis"] = diagnosis
            entry["card_id"] = str(stored.card_id)  # for `explain diagnostic_cards:<id>`
        options.append(entry)
    return {
        "question_id": question.question_id,
        "concept_id": question.concept_id,
        "concept_name": concept_name,
        "chapter_id": chapter_id,
        "chapter_name": chapter_name,
        "type": question.question_type,
        "correct_answer": question.key,
        "options": options,
        **({"card_id": str(question.cards[None].card_id)} if None in question.cards else {}),
    }


async def sheet(conn: Conn, version: str) -> dict[str, Any]:
    """The served questions of `version`, in question-id order, with their keys and cards."""
    questions = await ContentCache().served(conn, version)
    rows = await (
        await conn.execute(CHAPTERS, (sorted({q.concept_id for q in questions}),))
    ).fetchall()
    names = {str(r[0]): (str(r[1]), str(r[2]), str(r[3])) for r in rows}
    return {
        "version": version,
        "questions": [
            _entry(q, *names.get(q.concept_id, (q.concept_id, q.concept_id, q.concept_id)))
            for q in questions
        ],
    }


async def _run(url: str, version: str) -> dict[str, Any]:  # pragma: no cover - the job's entry
    async with await AsyncConnection.connect(url) as conn:
        return await sheet(conn, version)


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - the admin job's entry
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version")
    args = parser.parse_args(argv)
    found = asyncio.run(_run(os.environ["DATABASE_URL"], args.version))
    if not found["questions"]:
        print(json.dumps({"keysheet": "empty", "version": args.version}))
        return 1
    print(json.dumps({"keysheet": found}))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
