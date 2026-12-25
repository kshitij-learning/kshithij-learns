"""The tutor over HTTP (baseline §6.3, §12; B32), mounted only on the chat service.

POST /v1/tutor/messages streams Server-Sent Events:

    conversation  {"conversation_id": ...}          first, always
    progress      {"tool": ..., "label": ...}       as each tool runs
    answer        {"text": ...}                     the reply, in pieces, once it has passed
    citations     {"ids": [...]}                     the content ids the reply used
    done          {"outcome": ..., "message_id": ...}

The answer is held until the output guard passes (decision 4): grounding (every claim cites
an id a tool returned), LaTeX balance, Model Armor. Progress events stream at once. A cap
or a failing guard ends in a fixed reply with its outcome: limit, blocked, declined,
budget or fallback. GET /v1/tutor/conversations/{id} reads a conversation back.
"""

import asyncio
import hashlib
import json
import logging
import time
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from opentelemetry import trace
from pydantic import Field

from kshitij.kernel.db import runtime_transaction
from kshitij.kernel.errors import ApiError
from kshitij.kernel.events import emit as emit_event
from kshitij.kernel.models import StrictModel
from kshitij.llm.types import BudgetExceeded, LlmError
from kshitij.practice.api import Student, live, student_id
from kshitij.resilience import CircuitOpen, TimedOut
from kshitij.tutor import agent, guards, store

router = APIRouter(prefix="/v1/tutor", tags=["tutor"])
log = logging.getLogger(__name__)
WALL_SECONDS = 8.0  # §6.3
CHUNK = 60


class MessageIn(StrictModel):
    text: str = Field(min_length=1, max_length=1000)
    conversation_id: UUID | None = None


class MessageOut(StrictModel):
    message_id: int
    role: str
    text: str
    citations: list[str]
    outcome: str | None
    created_at: str


class ConversationOut(StrictModel):
    conversation_id: UUID
    messages: list[MessageOut]


def sse(event: str, data: dict[str, Any]) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n".encode()


def pieces(text: str, size: int = CHUNK) -> list[str]:
    """The reply in pieces of about `size` characters, split at spaces."""
    out: list[str] = []
    current = ""
    for word in text.split(" "):
        if current and len(current) + len(word) + 1 > size:
            out.append(current + " ")
            current = word
        else:
            current = f"{current} {word}" if current else word
    if current:
        out.append(current)
    return out


def ref(sid: UUID) -> str:
    """The ledger's student_ref: a hash, never the id itself (§9.1)."""
    return hashlib.sha256(f"tutor:{sid}".encode()).hexdigest()[:24]


async def _run(
    request: Request,
    sid: UUID,
    versions: tuple[str, ...],
    body: MessageIn,
    queue: asyncio.Queue[bytes | None],
) -> None:
    state = request.app.state
    pool = state.pool
    started = time.perf_counter()

    async def emit(event: str, data: dict[str, Any]) -> None:
        await queue.put(sse(event, data))

    async with runtime_transaction(pool, sid) as conn:
        conversation = await store.conversation(conn, sid, body.conversation_id)
        if conversation is None:
            await emit("error", {"code": "not_found", "message": "No such conversation."})
            return
        over = await store.sent_today(conn, sid) >= state.settings.tutor_daily_messages
        if not over:
            await store.add(conn, sid, conversation, "student", body.text)
    await emit("conversation", {"conversation_id": str(conversation)})

    exchange = agent.Exchange(sid, ref(sid), conversation, versions, emit)
    citations: tuple[str, ...] = ()
    if over:
        reply, outcome = guards.LIMIT, "limit"
    elif not await state.tutor_screen.prompt_ok(body.text):
        reply, outcome = guards.BLOCKED, "blocked"
    else:
        reply, outcome, citations = await _answer(request, sid, exchange, body.text)

    first_text = round((time.perf_counter() - started) * 1000)
    for piece in pieces(reply):
        await emit("answer", {"text": piece})
    await emit("citations", {"ids": list(citations)})
    latency = round((time.perf_counter() - started) * 1000)
    async with runtime_transaction(pool, sid) as conn:
        message_id = await store.add(
            conn,
            sid,
            conversation,
            "tutor",
            reply,
            citations=citations,
            outcome=outcome,
            cost=exchange.cost,
            latency_ms=latency,
        )
        if exchange.steps:
            await store.add_steps(conn, sid, message_id, exchange.steps)
    emit_event(
        "tutor_reply",
        outcome=outcome,
        first_text_ms=first_text,
        ms=latency,
        tool_steps=len(exchange.steps),
        model_calls=exchange.model_calls,
    )
    span = trace.get_current_span()
    span.set_attribute("kshitij.tutor.outcome", outcome)
    span.set_attribute("kshitij.tutor.tool_steps", len(exchange.steps))
    span.set_attribute("kshitij.tutor.model_calls", exchange.model_calls)
    await emit(
        "done",
        {
            "outcome": outcome,
            "message_id": message_id,
            "cost_usd": str(exchange.cost.quantize(Decimal("0.000001"))),
        },
    )


async def _answer(
    request: Request, sid: UUID, exchange: agent.Exchange, text: str
) -> tuple[str, str, tuple[str, ...]]:
    """(reply, outcome, citations) for a message the input guard let through."""
    state = request.app.state
    try:
        async with asyncio.timeout(WALL_SECONDS):
            outcome = await agent.ask(state.tutor_graph, exchange, text)
    except BudgetExceeded:
        return guards.BUDGET, "budget", ()
    except (LlmError, CircuitOpen, TimedOut, TimeoutError):
        async with runtime_transaction(state.pool, sid) as conn:
            latest = await store.latest_answer(conn, sid)
        link = f" Your latest report card: /app/report/{latest}" if latest else ""
        return guards.FALLBACK + link, "fallback", ()
    grounded = guards.ground(outcome.reply, outcome.allowed)
    if (
        grounded is None
        and outcome.results
        and guards.why_not(outcome.reply, outcome.allowed) == "no citation"
    ):
        try:  # one repair: the model adds the citations it left out (B32)
            async with asyncio.timeout(WALL_SECONDS):
                repaired = await agent.cite(state.tutor_gateway, exchange, outcome)
        except (LlmError, CircuitOpen, TimedOut, TimeoutError):
            repaired = outcome.reply
        trace.get_current_span().set_attribute("kshitij.tutor.citation_repair", True)
        outcome = agent.Outcome(repaired, outcome.allowed, outcome.results)
        grounded = guards.ground(outcome.reply, outcome.allowed)
    if grounded is None:
        reason = guards.why_not(outcome.reply, outcome.allowed)
        trace.get_current_span().set_attribute("kshitij.tutor.grounding_failure", reason)
        log.info("tutor reply declined: %s", reason)
        return guards.DECLINE, "declined", ()
    if not await state.tutor_screen.response_ok(grounded.text):
        return guards.BLOCKED, "blocked", ()
    return grounded.text, "answered", grounded.citations


@router.post("/messages")
async def send(body: MessageIn, request: Request, principal: Student) -> StreamingResponse:
    """Ask the tutor about your own practice. The reply streams as Server-Sent Events."""
    sid, versions = student_id(principal), await live(request)
    busy: set[UUID] = request.app.state.tutor_busy
    if sid in busy:  # one in-flight request per student (§7.2)
        raise ApiError(409, "tutor_busy", "Wait for the tutor's reply to your last message.")
    busy.add(sid)
    queue: asyncio.Queue[bytes | None] = asyncio.Queue()

    async def produce() -> None:
        try:
            await _run(request, sid, versions, body, queue)
        except Exception:  # an unexpected failure still ends the stream cleanly
            log.exception("tutor message failed")
            await queue.put(sse("error", {"code": "internal", "message": "Something went wrong."}))
        finally:
            busy.discard(sid)
            await queue.put(None)

    async def stream() -> AsyncIterator[bytes]:
        task = asyncio.create_task(produce())
        try:
            while (item := await queue.get()) is not None:
                yield item
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        # no-transform: proxies and compressors (the web's Next.js server) pass it through
        # unbuffered, so progress reaches the student as it happens (B43).
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationOut)
async def read(conversation_id: UUID, request: Request, principal: Student) -> ConversationOut:
    """One of your conversations with the tutor; another student's reads as not found."""
    sid = student_id(principal)
    async with runtime_transaction(request.app.state.pool, sid) as conn:
        found = await store.messages(conn, conversation_id)
    if found is None:
        raise ApiError(404, "not_found", f"No conversation {conversation_id}.")
    return ConversationOut(
        conversation_id=conversation_id,
        messages=[
            MessageOut(
                message_id=m.message_id,
                role=m.role,
                text=m.text,
                citations=m.citations,
                outcome=m.outcome,
                created_at=m.created_at.isoformat(),
            )
            for m in found
        ],
    )
