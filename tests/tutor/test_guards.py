"""The tutor's pure parts (B32): grounding, Model Armor's verdict and failing closed, the
SSE pieces, the history window, and carrying Gemini's call signatures."""

from typing import Any
from uuid import UUID

import pytest

from kshitij.llm.types import ToolCall
from kshitij.tutor import agent, api, guards


def test_a_grounded_reply_keeps_its_text_and_lists_its_citations() -> None:
    reply = (
        "Your answer used $t \\ge 1$. [[answer:4]] "
        "The fix is to check the base. [[card:ab-1]] [[answer:4]]"
    )
    grounded = guards.ground(reply, {"answer:4", "card:ab-1", "concept:X"})

    assert grounded is not None
    assert grounded.text == "Your answer used $t \\ge 1$. The fix is to check the base."
    assert grounded.citations == ("answer:4", "card:ab-1")


@pytest.mark.parametrize(
    "reply",
    [
        "The domain is $(1, 2]$.",  # no citation
        "See [[answer:5]].",  # not returned by a tool
        "[[none]]",
        "Partly [[answer:4]] and [[none]]",
        "Unbalanced $x [[answer:4]]",
    ],
)
def test_an_ungrounded_reply_does_not_pass(reply: str) -> None:
    assert guards.ground(reply, {"answer:4"}) is None


def test_model_armor_verdicts() -> None:
    assert guards.verdict({"sanitizationResult": {"filterMatchState": "NO_MATCH_FOUND"}})
    assert not guards.verdict({"sanitizationResult": {"filterMatchState": "MATCH_FOUND"}})
    assert not guards.verdict({})


async def test_model_armor_asks_the_regional_endpoint_and_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    armor = guards.ModelArmor("projects/p/locations/asia-south1/templates/kshitij-tutor")
    assert armor.base == (
        "https://modelarmor.asia-south1.rep.googleapis.com/v1/"
        "projects/p/locations/asia-south1/templates/kshitij-tutor"
    )
    seen: list[tuple[str, dict[str, Any]]] = []

    def answer(verb: str, body: dict[str, Any]) -> dict[str, Any]:
        seen.append((verb, body))
        return {"sanitizationResult": {"filterMatchState": "NO_MATCH_FOUND"}}

    monkeypatch.setattr(armor, "_post", answer)
    assert await armor.prompt_ok("hi")
    assert await armor.response_ok("hello")
    assert seen == [
        ("sanitizeUserPrompt", {"userPromptData": {"text": "hi"}}),
        ("sanitizeModelResponse", {"modelResponseData": {"text": "hello"}}),
    ]

    def down(verb: str, body: dict[str, Any]) -> dict[str, Any]:
        raise ConnectionError("unreachable")

    monkeypatch.setattr(armor, "_post", down)
    assert not await armor.prompt_ok("hi")  # fail closed

    no = guards.NoScreen()
    assert await no.prompt_ok("x")
    assert await no.response_ok("x")


def test_a_reply_streams_in_pieces_that_rejoin_exactly() -> None:
    text = "Before removing a log, check its base. If the base lies between 0 and 1, reverse it."
    parts = api.pieces(text, 20)
    assert "".join(parts) == text
    assert all(len(p) <= 21 for p in parts[:-1])
    assert api.pieces("") == []
    assert api.ref(UUID(int=1)) != str(UUID(int=1))  # hashed, never the id


def test_the_history_window_keeps_the_last_eight_student_messages() -> None:
    turns: list[dict[str, Any]] = []
    for i in range(10):
        turns += [{"role": "user", "text": f"q{i}"}, {"role": "model", "text": f"a{i}"}]
    kept = agent.window(turns)
    assert [t["text"] for t in kept if t["role"] == "user"] == [f"q{i}" for i in range(2, 10)]
    assert agent.window(turns[:4]) == turns[:4]


def test_a_tool_call_round_trips_with_its_signature() -> None:
    call = ToolCall("get_probe", {"misconception_id": "M"}, "id-1", b"\x00sig")
    turn = agent.to_turn({"role": "model", "text": "", "calls": [agent.from_call(call)]})
    assert turn.calls == (call,)
    unsigned = agent.to_turn({"role": "model", "calls": [agent.from_call(ToolCall("x", {}))]})
    assert unsigned.calls[0].signature is None


def test_citations_are_removed_without_leaving_stray_punctuation() -> None:
    reply = (
        "Review inequalities and logs [[concept:A]], [[concept:B]]. Then practise [[concept:A]] ."
    )
    grounded = guards.ground(reply, {"concept:A", "concept:B"})
    assert grounded is not None
    assert grounded.text == "Review inequalities and logs. Then practise."


def test_why_a_reply_failed_grounding() -> None:
    assert guards.why_not("plain", {"a:1"}) == "no citation"
    assert guards.why_not("[[none]]", {"a:1"}) == "said none"
    assert guards.why_not("x [[a:2]]", {"a:1"}) == "cited unknown ['a:2']"
    assert guards.why_not("$x [[a:1]]", {"a:1"}) == "unbalanced LaTeX"


def test_the_fake_model_looks_up_recent_answers_then_cites_one() -> None:
    from kshitij.llm.fake import plain_reply
    from kshitij.llm.types import ConverseRequest, ToolSpec, Turn

    tools = (ToolSpec("get_my_recent_reports", "x", {}),)
    first = plain_reply(ConverseRequest("m", "l", "s", (Turn("user", "hi"),), tools, None, 64))
    assert first.calls[0].name == "get_my_recent_reports"

    after = (Turn("user", "hi"), Turn("model", calls=first.calls))
    found = (*after, Turn("tool", name="get_my_recent_reports", result={"ids": ["answer:7"]}))
    assert plain_reply(ConverseRequest("m", "l", "s", found, tools, None, 64)).text.endswith(
        "[[answer:7]]"
    )
    empty = (*after, Turn("tool", name="get_my_recent_reports", result={"ids": []}))
    assert plain_reply(ConverseRequest("m", "l", "s", empty, tools, None, 64)).text == "[[none]]"
