"""The tutor's ReAct loop on LangGraph (baseline §6.3, Pattern C; B32 decision 1).

Two nodes: `model` asks the gateway for the next step (tool calls or a final answer),
`tools` runs the calls in the student's own transaction. At most four tool steps: after the
fourth the model is asked once more with no tools, so it must answer from what it has. The
graph's state (the conversation's turns and the ids its tools returned) is checkpointed per
conversation by the Postgres checkpointer, so a conversation resumes where it was left.

The model step is the gateway's `converse`, never a LangChain model wrapper, so every call
is budgeted, ledgered and behind the chat breaker (§4.1 rule 5).
"""

import json
import operator
import time
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Annotated, Any, TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from langgraph.types import Checkpointer

from kshitij.kernel.db import runtime_transaction
from kshitij.llm.gateway import ConverseCall, Gateway
from kshitij.llm.types import ToolCall, Turn
from kshitij.practice.content import ContentCache
from kshitij.tutor import tools

MAX_TOOL_STEPS = 4
HISTORY_TURNS = 8  # student messages kept in the prompt, with everything after the oldest
PROMPT = ("tutor", "v1")

Emit = Callable[[str, dict[str, Any]], Awaitable[None]]


@dataclass
class Exchange:
    """What one student message costs and does, collected while the graph runs (not
    checkpointed): the progress events go to the client, the steps to `tutor_steps`."""

    student_id: UUID
    student_ref: str
    conversation_id: UUID
    versions: tuple[str, ...]
    emit: Emit
    cost: Decimal = Decimal(0)
    model_calls: int = 0
    steps: list[dict[str, Any]] = field(default_factory=list)


CURRENT: ContextVar[Exchange] = ContextVar("tutor_exchange")


class State(TypedDict):
    turns: Annotated[list[dict[str, Any]], operator.add]
    ids: Annotated[list[str], operator.add]
    steps: int


def to_turn(d: dict[str, Any]) -> Turn:
    return Turn(
        role=d["role"],
        text=d.get("text", ""),
        calls=tuple(
            ToolCall(
                c["name"],
                c["args"],
                c.get("call_id"),
                bytes.fromhex(c["signature"]) if c.get("signature") else None,
            )
            for c in d.get("calls", [])
        ),
        name=d.get("name"),
        result=d.get("result"),
        call_id=d.get("call_id"),
    )


def from_call(c: ToolCall) -> dict[str, Any]:
    return {
        "name": c.name,
        "args": c.args,
        "call_id": c.call_id,
        "signature": c.signature.hex() if c.signature else None,
    }


def window(turns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The last HISTORY_TURNS student messages and everything after the oldest of them."""
    starts = [i for i, t in enumerate(turns) if t["role"] == "user"]
    return turns[starts[-HISTORY_TURNS] :] if len(starts) > HISTORY_TURNS else turns


LABELS = {
    "get_my_recent_reports": "Looking at your recent answers",
    "get_report_card": "Opening your report card",
    "get_concept_summary": "Reading about the concept",
    "get_my_gap_profile": "Checking your gap profile",
    "get_prerequisites": "Finding what to revise first",
    "search_concepts": "Searching the concepts",
    "get_probe": "Looking up the quick check",
}


def build(gateway: Gateway, pool: Any, cache: ContentCache, saver: Checkpointer) -> Any:
    """The compiled graph; `pool` is the API's pool (tools run as the student)."""

    async def model(state: State) -> dict[str, Any]:
        ex = CURRENT.get()
        offer = state["steps"] < MAX_TOOL_STEPS
        result = await gateway.converse(
            ConverseCall(
                *PROMPT,
                tier="chat",
                turns=tuple(to_turn(t) for t in window(state["turns"])),
                tools=tuple(t.spec() for t in tools.TOOLS.values()) if offer else (),
                entity_type="tutor_conversation",
                entity_id=str(ex.conversation_id),
                student_ref=ex.student_ref,
            )
        )
        ex.cost += result.cost_usd
        ex.model_calls += 1
        calls = result.calls if offer else ()
        return {
            "turns": [
                {"role": "model", "text": result.text, "calls": [from_call(c) for c in calls]}
            ]
        }

    async def run_tools(state: State) -> dict[str, Any]:
        ex = CURRENT.get()
        last = state["turns"][-1]
        out: list[dict[str, Any]] = []
        ids: list[str] = []
        step = state["steps"] + 1
        async with runtime_transaction(pool, ex.student_id) as conn:
            ctx = tools.Context(conn, ex.student_id, ex.versions, cache)
            for c in last["calls"]:
                await ex.emit(
                    "progress", {"tool": c["name"], "label": LABELS.get(c["name"], c["name"])}
                )
                started = time.perf_counter()
                result = await tools.call(ctx, c["name"], c["args"])
                returned = [str(i) for i in result.get("ids", [])]
                ex.steps.append(
                    {
                        "step": step,
                        "tool": c["name"],
                        "arguments": c["args"],
                        "result_ids": returned,
                        "latency_ms": round((time.perf_counter() - started) * 1000),
                    }
                )
                ids += returned
                out.append(
                    {"role": "tool", "name": c["name"], "result": result, "call_id": c["call_id"]}
                )
        return {"turns": out, "ids": ids, "steps": step}

    def route(state: State) -> str:
        last = state["turns"][-1]
        return "tools" if last["role"] == "model" and last.get("calls") else END

    graph = StateGraph(State)
    graph.add_node("model", model)
    graph.add_node("tools", run_tools)
    graph.add_edge(START, "model")
    graph.add_conditional_edges("model", route, {"tools": "tools", END: END})
    graph.add_edge("tools", "model")
    return graph.compile(checkpointer=saver)


@dataclass(frozen=True)
class Outcome:
    reply: str
    allowed: set[str]
    results: list[dict[str, Any]]  # this message's tool results, for a citation repair


async def ask(graph: Any, exchange: Exchange, text: str) -> Outcome:
    """Run one student message through the graph; the final model text and every id the
    conversation's tools have returned."""
    token = CURRENT.set(exchange)
    try:
        state = await graph.ainvoke(
            {"turns": [{"role": "user", "text": text}], "ids": [], "steps": 0},
            {"configurable": {"thread_id": str(exchange.conversation_id)}},
        )
    finally:
        CURRENT.reset(token)
    turns = state["turns"]
    start = max(i for i, t in enumerate(turns) if t["role"] == "user")
    results = [t["result"] for t in turns[start:] if t["role"] == "tool"]
    return Outcome(turns[-1].get("text", ""), set(state["ids"]), results)


CITE = ("tutor_cite", "v1")


async def cite(gateway: Gateway, exchange: Exchange, outcome: Outcome) -> str:
    """One repair for a reply that forgot its citations: the model adds them from this
    message's tool results, changing nothing else; the caller grounds the result again."""
    result = await gateway.converse(
        ConverseCall(
            *CITE,
            tier="chat",
            turns=(Turn("user", "Add the citations."),),
            variables={
                "results": json.dumps(outcome.results, ensure_ascii=False)[:12000],
                "reply": outcome.reply,
            },
            entity_type="tutor_conversation",
            entity_id=str(exchange.conversation_id),
            student_ref=exchange.student_ref,
        )
    )
    exchange.cost += result.cost_usd
    exchange.model_calls += 1
    return result.text
