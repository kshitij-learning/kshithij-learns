"""The key sheet of a content version (B25 switch-over): for every question the version serves,
its concept, its key and what each option's card is. Read only.

The e2e tests and the demo script need to know which option is right and which one shows a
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


def _entry(question: Question, concept_name: str) -> dict[str, Any]:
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
        options.append(entry)
    return {
        "question_id": question.question_id,
        "concept_id": question.concept_id,
        "concept_name": concept_name,
        "type": question.question_type,
        "correct_answer": question.key,
        "options": options,
    }


async def sheet(conn: Conn, version: str) -> dict[str, Any]:
    """The served questions of `version`, in question-id order, with their keys and cards."""
    questions = await ContentCache().served(conn, version)
    rows = await (
        await conn.execute(
            "SELECT concept_id, name FROM concept_nodes WHERE concept_id = ANY(%s)",
            (sorted({q.concept_id for q in questions}),),
        )
    ).fetchall()
    names = {str(r[0]): str(r[1]) for r in rows}
    return {
        "version": version,
        "questions": [_entry(q, names.get(q.concept_id, q.concept_id)) for q in questions],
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
