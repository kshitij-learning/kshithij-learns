"""Each tutor tool against the fixture, run as the student (B32): what it returns, the ids it
offers for citation, and what it never reveals."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import psycopg
import pytest

from kshitij.kernel.db import runtime_transaction
from kshitij.practice.content import ContentCache
from kshitij.tutor import tools
from tests.tutor.conftest import VERSION, Chat, option, right

MIS = "FIX.MIS.FUNC_DOMAIN.01"


class OwnPool:
    """One fresh connection per use, in the test's own event loop (the app's pool lives in
    the test client's loop)."""

    def __init__(self, url: str) -> None:
        self.url = url

    @asynccontextmanager
    async def connection(
        self, timeout: float | None = None
    ) -> AsyncIterator[psycopg.AsyncConnection[Any]]:
        async with await psycopg.AsyncConnection.connect(self.url) as conn:
            yield conn


async def run(chat: Chat, uid: str, name: str, **args: Any) -> dict[str, Any]:
    pool: Any = OwnPool(chat.url)
    async with runtime_transaction(pool, chat.students[uid]) as conn:
        ctx = tools.Context(conn, chat.students[uid], (VERSION,), ContentCache())
        return await tools.call(ctx, name, args)


@pytest.fixture
def answered(chat: Chat) -> dict[str, int]:
    return {
        "wrong": chat.answer("student-a", "FIX_Q01", option("FIX_Q01", "misconception", MIS)),
        "right": chat.answer("student-a", "FIX_Q02", right("FIX_Q02")),
    }


async def test_recent_reports_and_one_report_card(chat: Chat, answered: dict[str, int]) -> None:
    recent = await run(chat, "student-a", "get_my_recent_reports", limit=5)
    assert recent["ids"] == [f"answer:{answered['right']}", f"answer:{answered['wrong']}"]
    assert recent["reports"][1]["card"] == {
        "card_type": "misconception",
        "concept": "Domain of a function",
        "misconception_id": MIS,
    }

    card = await run(chat, "student-a", "get_report_card", answer_id=answered["wrong"])
    assert card["is_correct"] is False
    assert card["card"]["root_belief"]
    assert "probe" not in card["card"]  # the probe's key stays out of the tutor's hands
    assert card["ids"][0] == f"answer:{answered['wrong']}"
    assert card["ids"][1].startswith("card:")

    theirs = await run(chat, "student-b", "get_report_card", answer_id=answered["wrong"])
    assert theirs == {"error": "no such answer of yours", "ids": []}


async def test_concepts_prerequisites_and_search(chat: Chat) -> None:
    summary = await run(chat, "student-a", "get_concept_summary", concept_id="FIX.MAT.FUNC.DOMAIN")
    assert summary["name"] == "Domain of a function"
    assert summary["part_of"] == {"concept_id": "FIX.MAT.FUNC", "name": "Functions"}
    assert f"misconception:{MIS}" in summary["ids"]
    assert (await run(chat, "student-a", "get_concept_summary", concept_id="FIX.NONE"))["ids"] == []

    prereqs = await run(chat, "student-a", "get_prerequisites", concept_id="FIX.MAT.FUNC.DOMAIN")
    assert {p["id"] for p in prereqs["prerequisites"]} == {
        "concept:FIX.MAT.LOG.PROPS",
        "concept:FIX.MAT.INEQ",
    }

    found = await run(chat, "student-a", "search_concepts", query="logarithm")
    assert found["ids"] == ["concept:FIX.MAT.LOG.PROPS"]


async def test_a_probe_without_its_key_and_the_gap_profile(
    chat: Chat, answered: dict[str, int]
) -> None:
    probe = await run(chat, "student-a", "get_probe", misconception_id=MIS)
    assert probe["prompt"].startswith("If")
    assert "correct_label" not in probe
    assert len(probe["options"]) == 4
    assert (await run(chat, "student-a", "get_probe", misconception_id="FIX.MIS.NONE"))["ids"] == []

    gaps = await run(chat, "student-a", "get_my_gap_profile")
    assert gaps["ids"] == ["gap:FIX.MAT.FUNC.DOMAIN"]
    assert gaps["gaps"][0]["evidence_count"] == 2


async def test_unknown_tools_and_bad_arguments_come_back_as_errors(chat: Chat) -> None:
    assert (await run(chat, "student-a", "delete_everything"))[
        "error"
    ] == "no tool delete_everything"
    bad = await run(chat, "student-a", "get_report_card", answer_id="x")
    assert bad["error"].startswith("bad arguments")
    assert bad["ids"] == []
    # No tool takes a student id; one sent anyway is refused as an unknown field.
    sneaky = await run(chat, "student-a", "get_my_gap_profile", student_id="someone")
    assert sneaky["error"].startswith("bad arguments")
    assert all(t.read_only and t.role == "student" for t in tools.TOOLS.values())
    assert all(
        "student" not in t.input.model_json_schema().get("properties", {})
        for t in tools.TOOLS.values()
    )
