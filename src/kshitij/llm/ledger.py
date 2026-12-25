"""The cost ledger in Postgres (baseline §9.1): prices, calls, the prompt registry, budget
totals, the result cache and explicit context caches."""

import datetime
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID

from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from kshitij.kernel.events import emit
from kshitij.llm.prompts import Prompt
from kshitij.llm.types import PriceMissing, PromptError, ProviderResponse

Pool = AsyncConnectionPool[AsyncConnection[tuple[Any, ...]]]
MILLION = Decimal(1_000_000)
CENT_FRACTION = Decimal("0.00000001")


@dataclass(frozen=True)
class Price:
    price_id: int
    input_per_mtok: Decimal
    output_per_mtok: Decimal
    cached_per_mtok: Decimal
    cache_storage_per_mtok_hour: Decimal | None = None  # None: no explicit caching

    def storage_cost(self, tokens: int, seconds: int) -> Decimal:
        """Explicit cache storage, charged up front for the whole planned lifetime."""
        rate = self.cache_storage_per_mtok_hour or Decimal(0)
        return (tokens * rate * seconds / 3600 / MILLION).quantize(CENT_FRACTION)

    def cost(self, response: ProviderResponse) -> Decimal:
        """Cached input at the cache rate, the rest at the input rate; thinking bills as output."""
        uncached = response.input_tokens - response.cached_tokens
        total = (
            uncached * self.input_per_mtok
            + response.cached_tokens * self.cached_per_mtok
            + (response.output_tokens + response.thinking_tokens) * self.output_per_mtok
        ) / MILLION
        return total.quantize(CENT_FRACTION)


@dataclass(frozen=True)
class CallRecord:
    service: str
    task: str
    prompt_version: str | None  # None for calls without a prompt file (embeddings)
    tier: str
    model: str
    location: str
    attempt: int
    status: str
    trace_id: str | None = None
    run_id: str | None = None
    entity_type: str | None = None
    entity_id: str | None = None
    student_ref: str | None = None
    response: ProviderResponse | None = None
    latency_ms: int | None = None
    price: Price | None = None
    cache_key: str | None = None
    mode: str = "live"
    batch_id: UUID | None = None
    storage_cost: Decimal = Decimal(0)

    @property
    def cost(self) -> Decimal:
        if self.price is None or self.response is None:
            return Decimal(0)
        return self.price.cost(self.response) + self.storage_cost


@dataclass(frozen=True)
class CachedResult:
    call_id: UUID
    text: str
    data: Any


@dataclass(frozen=True)
class Decision:
    """One automated decision (baseline §9.2). inputs_ref items are '<entity_type>:<id>'."""

    kind: str
    entity_type: str
    entity_id: str
    outcome: str
    actor: str = "system"
    reason: str | None = None
    confidence: Decimal | None = None
    alternatives: dict[str, Any] | None = None
    inputs_ref: tuple[str, ...] = ()
    prompt_version: str | None = None
    call_id: UUID | None = None
    trace_id: str | None = None


@dataclass(frozen=True)
class ContextCache:
    """An explicit context cache the gateway created; pass it to `Call(cache=...)`."""

    cache_id: UUID
    provider_name: str
    task: str
    version: str
    tier: str
    model: str
    location: str
    content_sha256: str
    tokens: int
    expires_at: datetime.datetime


class LedgerStore(Protocol):
    async def register_prompt(self, prompt: Prompt) -> None: ...
    async def price(
        self, model: str, location: str, on: datetime.date, mode: str = "live"
    ) -> Price: ...
    async def spent(
        self, service: str, run_id: str | None, since: datetime.datetime
    ) -> tuple[Decimal, Decimal]: ...
    async def record(self, call: CallRecord) -> UUID: ...
    async def cached(self, cache_key: str) -> CachedResult | None: ...
    async def store_result(self, cache_key: str, call_id: UUID, text: str, data: Any) -> None: ...
    async def record_cache(self, service: str, cache: ContextCache, call_id: UUID) -> None: ...
    async def cache_extended(self, cache: ContextCache) -> None: ...
    async def cache_deleted(self, cache: ContextCache) -> None: ...
    async def record_decision(self, decision: Decision) -> UUID: ...


def endpoint_of(location: str) -> str:
    return "global" if location == "global" else "regional"


class Ledger:
    def __init__(self, pool: Pool) -> None:
        self.pool = pool

    async def register_prompt(self, prompt: Prompt) -> None:
        async with self.pool.connection() as conn:
            await conn.execute(
                "INSERT INTO prompt_versions (task, version, sha256) VALUES (%s, %s, %s) "
                "ON CONFLICT (task, version) DO NOTHING",
                (prompt.task, prompt.version, prompt.sha256),
            )
            row = await (
                await conn.execute(
                    "SELECT sha256 FROM prompt_versions WHERE task = %s AND version = %s",
                    (prompt.task, prompt.version),
                )
            ).fetchone()
        if row is None or row[0] != prompt.sha256:
            raise PromptError(f"{prompt.task}/{prompt.version} changed after registration")

    async def price(
        self, model: str, location: str, on: datetime.date, mode: str = "live"
    ) -> Price:
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute(
                    "SELECT price_id, input_per_mtok, output_per_mtok, cached_per_mtok, "
                    "cache_storage_per_mtok_hour FROM model_prices WHERE model = %s "
                    "AND mode = %s AND endpoint = %s "
                    "AND valid_from <= %s AND (valid_to IS NULL OR valid_to > %s)",
                    (model, mode, endpoint_of(location), on, on),
                )
            ).fetchone()
        if row is None:
            raise PriceMissing(f"no {mode} price for {model} at {location} on {on}")
        return Price(*row)

    async def spent(
        self, service: str, run_id: str | None, since: datetime.datetime
    ) -> tuple[Decimal, Decimal]:
        """(spent by the service since `since`, spent by the run so far).

        Both include what open batch jobs hold in reserve (§7.3: a batch is refused before
        it is sent if its worst case would cross a cap), whatever day they were sent.
        """
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute(
                    "SELECT (SELECT coalesce(sum(cost_usd), 0) FROM llm_calls "
                    "  WHERE service = %(service)s AND created_at >= %(since)s) "
                    "+ (SELECT coalesce(sum(reserved_usd), 0) FROM llm_batches "
                    "  WHERE service = %(service)s AND collected_at IS NULL), "
                    "(SELECT coalesce(sum(cost_usd), 0) FROM llm_calls WHERE run_id = %(run)s) "
                    "+ (SELECT coalesce(sum(reserved_usd), 0) FROM llm_batches "
                    "  WHERE run_id = %(run)s AND collected_at IS NULL)",
                    {"service": service, "since": since, "run": run_id},
                )
            ).fetchone()
        day, run = row if row is not None else (0, 0)  # an aggregate always returns one row
        return Decimal(day), Decimal(run)

    async def record(self, call: CallRecord) -> UUID:
        r = call.response
        emit(
            "model_call",
            service=call.service,
            task=call.task,
            tier=call.tier,
            model=call.model,
            status=call.status,
            ms=call.latency_ms,
            cost_usd=float(call.cost),
        )
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute(
                    "INSERT INTO llm_calls (trace_id, service, task, prompt_version, tier, model, "
                    "location, mode, entity_type, entity_id, run_id, student_ref, attempt, "
                    "input_tokens, cached_tokens, output_tokens, thinking_tokens, latency_ms, "
                    "finish_reason, status, price_id, cost_usd, cache_key, batch_id) VALUES "
                    "(%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
                    "%s, %s, %s, %s, %s, %s) RETURNING call_id",
                    (
                        call.trace_id,
                        call.service,
                        call.task,
                        call.prompt_version,
                        call.tier,
                        call.model,
                        call.location,
                        call.mode,
                        call.entity_type,
                        call.entity_id,
                        call.run_id,
                        call.student_ref,
                        call.attempt,
                        r.input_tokens if r else 0,
                        r.cached_tokens if r else 0,
                        r.output_tokens if r else 0,
                        r.thinking_tokens if r else 0,
                        call.latency_ms,
                        r.finish_reason if r else None,
                        call.status,
                        call.price.price_id if call.price else None,
                        call.cost,
                        call.cache_key,
                        call.batch_id,
                    ),
                )
            ).fetchone()
        if row is None:
            raise RuntimeError("INSERT ... RETURNING returned no row")
        return UUID(str(row[0]))

    async def cached(self, cache_key: str) -> CachedResult | None:
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute(
                    "SELECT call_id, text, data FROM llm_results WHERE cache_key = %s", (cache_key,)
                )
            ).fetchone()
        return CachedResult(UUID(str(row[0])), row[1], row[2]) if row else None

    async def store_result(self, cache_key: str, call_id: UUID, text: str, data: Any) -> None:
        async with self.pool.connection() as conn:
            await conn.execute(
                "INSERT INTO llm_results (cache_key, call_id, text, data) VALUES (%s, %s, %s, %s) "
                "ON CONFLICT (cache_key) DO NOTHING",
                (cache_key, call_id, text, json.dumps(data) if data is not None else None),
            )

    async def record_cache(self, service: str, cache: ContextCache, call_id: UUID) -> None:
        async with self.pool.connection() as conn:
            await conn.execute(
                "INSERT INTO llm_context_caches (cache_id, provider_name, service, task, "
                "prompt_version, model, location, content_sha256, tokens, expires_at, call_id) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    cache.cache_id,
                    cache.provider_name,
                    service,
                    cache.task,
                    cache.version,
                    cache.model,
                    cache.location,
                    cache.content_sha256,
                    cache.tokens,
                    cache.expires_at,
                    call_id,
                ),
            )

    async def cache_extended(self, cache: ContextCache) -> None:
        async with self.pool.connection() as conn:
            await conn.execute(
                "UPDATE llm_context_caches SET expires_at = %s WHERE cache_id = %s",
                (cache.expires_at, cache.cache_id),
            )

    async def cache_deleted(self, cache: ContextCache) -> None:
        async with self.pool.connection() as conn:
            await conn.execute(
                "UPDATE llm_context_caches SET deleted_at = now() WHERE cache_id = %s",
                (cache.cache_id,),
            )

    async def record_decision(self, decision: Decision) -> UUID:
        return await record_decision(self.pool, decision)


async def record_decision(pool: Pool, decision: Decision) -> UUID:
    """Append one decision_log row (the table refuses updates and deletes)."""
    async with pool.connection() as conn:
        return await insert_decision(conn, decision)


async def insert_decision(conn: AsyncConnection[tuple[Any, ...]], decision: Decision) -> UUID:
    """`record_decision` on a connection the caller holds, so the decision commits (or rolls
    back) with the caller's own writes."""
    d = decision
    row = await (
        await conn.execute(
            "INSERT INTO decision_log (trace_id, kind, entity_type, entity_id, inputs_ref, "
            "outcome, confidence, reason, alternatives, actor, prompt_version, call_id) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING decision_id",
            (
                d.trace_id,
                d.kind,
                d.entity_type,
                d.entity_id,
                list(d.inputs_ref),
                d.outcome,
                d.confidence,
                d.reason,
                json.dumps(d.alternatives, default=str) if d.alternatives is not None else None,
                d.actor,
                d.prompt_version,
                d.call_id,
            ),
        )
    ).fetchone()
    if row is None:
        raise RuntimeError("INSERT ... RETURNING returned no row")
    return UUID(str(row[0]))
