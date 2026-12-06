"""Embeddings through the gateway (baseline §7, M3; B05).

Each text is one request (Vertex takes one text per call for gemini-embedding-001), priced,
budgeted, retried and logged like any model call, and answered from the result cache when the
same model, size, task type, title and text were embedded before. Every vector is checked
for its size and L2-normalised here: gemini-embedding-001 normalises only its 3072-d output.

`embed_many` is all or nothing (§7: "no partial vectors written"): if one text fails, the
rest are cancelled and nothing is returned, so a caller can never store half a set.
"""

import asyncio
import hashlib
import json
import math
import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from opentelemetry import trace

from kshitij.llm.gateway import Gateway, retryable
from kshitij.llm.ledger import CallRecord
from kshitij.llm.routing import EmbeddingRoute
from kshitij.llm.types import (
    EmbeddingInvalid,
    EmbedRequest,
    EmbedResponse,
    ProviderError,
    ProviderResponse,
    TaskType,
)
from kshitij.resilience import Bulkhead, RetryPolicy, TimedOut, retry, with_timeout

# §7.1: embeddings get 10 s and two retries, with their own breaker.
EMBED_TIMEOUT_SECONDS = 10.0
EMBED_RETRY = RetryPolicy(attempts=3, base_delay=0.5, max_delay=8.0)
TASK = "embed"


@dataclass(frozen=True)
class EmbedText:
    text: str
    task_type: TaskType
    title: str | None = None
    entity_type: str | None = None
    entity_id: str | None = None


@dataclass(frozen=True)
class Embedding:
    values: list[float]
    model: str
    dimensions: int
    task_type: TaskType
    text_sha256: str
    call_id: UUID
    cost_usd: Decimal
    cached: bool


def normalise(values: list[float], dimensions: int) -> list[float]:
    """The unit vector, after checking the size (M3)."""
    if len(values) != dimensions:
        raise EmbeddingInvalid(f"expected {dimensions} values, got {len(values)}")
    norm = math.sqrt(math.fsum(v * v for v in values))
    if not math.isfinite(norm) or norm == 0:
        raise EmbeddingInvalid("the vector has no direction (zero or non-finite length)")
    return [v / norm for v in values]


def text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def as_pgvector(values: list[float]) -> str:
    """pgvector's text form, so no client-side vector type is needed."""
    return "[" + ",".join(repr(v) for v in values) + "]"


class Embedder:
    def __init__(
        self,
        gateway: Gateway,
        route: EmbeddingRoute,
        timeout_seconds: float = EMBED_TIMEOUT_SECONDS,
        retry_policy: RetryPolicy = EMBED_RETRY,
    ) -> None:
        self.gateway = gateway
        self.route = route
        self.timeout_seconds = timeout_seconds
        self.retry_policy = retry_policy
        self.bulkhead = Bulkhead("embed", route.max_concurrent)

    @property
    def model(self) -> str:
        return self.route.model

    @property
    def dimensions(self) -> int:
        return self.route.dimensions

    async def embed(self, item: EmbedText, run_id: str | None = None) -> Embedding:
        if not item.text.strip():
            raise EmbeddingInvalid("cannot embed empty text")
        if item.title is not None and item.task_type != "RETRIEVAL_DOCUMENT":
            raise EmbeddingInvalid("a title is only valid with RETRIEVAL_DOCUMENT")
        gateway = self.gateway
        location = self.route.location
        digest = text_sha256(item.text)
        key = self._key(item)
        record = self._recorder(item, location, key, run_id)

        hit = await gateway.ledger.cached(key)
        if hit is not None:
            call_id = await gateway.ledger.record(record(0, "cache_hit"))
            return self._embedding(hit.data, item, digest, call_id, Decimal(0), True)

        await gateway.check_budget(run_id, None, record(0, "budget_stop"))
        price = await gateway.ledger.price(self.model, location, gateway.today().date())
        request = EmbedRequest(
            self.model, location, item.text, item.task_type, self.dimensions, item.title
        )
        breaker = gateway.breaker(self.model, location)
        attempts = 0

        async def attempt() -> tuple[EmbedResponse, list[float], CallRecord, UUID]:
            nonlocal attempts
            attempts += 1
            started = time.perf_counter()
            try:
                response = await with_timeout(
                    self.model, self.timeout_seconds, lambda: gateway.provider.embed(request)
                )
            except (TimedOut, ProviderError) as exc:
                status = "timeout" if isinstance(exc, TimedOut) else "error"
                await gateway.ledger.record(record(attempts, status, latency_ms=_ms(started)))
                raise
            billed = ProviderResponse("", "STOP", response.tokens, 0, 0, 0)
            try:
                values = normalise(response.values, self.dimensions)
            except EmbeddingInvalid:
                await gateway.ledger.record(record(attempts, "error", response=billed, price=price))
                raise
            row = record(attempts, "ok", response=billed, price=price, latency_ms=_ms(started))
            return response, values, row, await gateway.ledger.record(row)

        _, values, row, call_id = await retry(
            lambda: self.bulkhead.call(lambda: breaker.call(attempt)),
            self.retry_policy,
            retryable,
        )
        await gateway.ledger.store_result(key, call_id, "", values)
        return self._embedding(values, item, digest, call_id, row.cost, False)

    async def embed_many(
        self, items: list[EmbedText], run_id: str | None = None
    ) -> list[Embedding]:
        """All or nothing, in the order given: the first failure cancels the rest and is
        raised as itself. At most `max_concurrent` run at once, so a long list waits its turn
        rather than overflowing the bulkhead (found in B14: >16 texts failed with 503)."""
        gate = asyncio.Semaphore(self.route.max_concurrent)

        async def one(item: EmbedText) -> Embedding:
            async with gate:
                return await self.embed(item, run_id)

        try:
            async with asyncio.TaskGroup() as group:
                tasks = [group.create_task(one(item)) for item in items]
        except BaseExceptionGroup as failed:
            raise failed.exceptions[0] from None
        return [task.result() for task in tasks]

    def _key(self, item: EmbedText) -> str:
        material = {
            "model": self.model,
            "dimensions": self.dimensions,
            "task_type": item.task_type,
            "title": item.title,
            "text": item.text,
        }
        return "embed:" + hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()

    def _recorder(self, item: EmbedText, location: str, key: str, run_id: str | None) -> Any:
        context = trace.get_current_span().get_span_context()
        trace_id = format(context.trace_id, "032x") if context.is_valid else None

        def make(attempt: int, status: str, **fields: Any) -> CallRecord:
            return CallRecord(
                service=self.gateway.service,
                task=TASK,
                prompt_version=None,
                tier="embed",
                model=self.model,
                location=location,
                attempt=attempt,
                status=status,
                trace_id=trace_id,
                run_id=run_id,
                entity_type=item.entity_type,
                entity_id=item.entity_id,
                cache_key=key,
                **fields,
            )

        return make

    def _embedding(
        self,
        values: Any,
        item: EmbedText,
        digest: str,
        call_id: UUID,
        cost: Decimal,
        cached: bool,
    ) -> Embedding:
        return Embedding(
            list(values),
            self.model,
            self.dimensions,
            item.task_type,
            digest,
            call_id,
            cost,
            cached,
        )


def _ms(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)
