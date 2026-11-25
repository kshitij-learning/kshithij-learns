"""The cost ledger in Postgres (baseline §9.1): prices, calls, the prompt registry, budget
totals and the result cache."""

import datetime
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID

from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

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
    prompt_version: str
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

    @property
    def cost(self) -> Decimal:
        if self.price is None or self.response is None:
            return Decimal(0)
        return self.price.cost(self.response)


@dataclass(frozen=True)
class CachedResult:
    call_id: UUID
    text: str
    data: Any


class LedgerStore(Protocol):
    async def register_prompt(self, prompt: Prompt) -> None: ...
    async def price(self, model: str, location: str, on: datetime.date) -> Price: ...
    async def spent(
        self, service: str, run_id: str | None, since: datetime.datetime
    ) -> tuple[Decimal, Decimal]: ...
    async def record(self, call: CallRecord) -> UUID: ...
    async def cached(self, cache_key: str) -> CachedResult | None: ...
    async def store_result(self, cache_key: str, call_id: UUID, text: str, data: Any) -> None: ...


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

    async def price(self, model: str, location: str, on: datetime.date) -> Price:
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute(
                    "SELECT price_id, input_per_mtok, output_per_mtok, cached_per_mtok "
                    "FROM model_prices WHERE model = %s AND mode = 'live' AND endpoint = %s "
                    "AND valid_from <= %s AND (valid_to IS NULL OR valid_to > %s)",
                    (model, endpoint_of(location), on, on),
                )
            ).fetchone()
        if row is None:
            raise PriceMissing(f"no live price for {model} at {location} on {on}")
        return Price(*row)

    async def spent(
        self, service: str, run_id: str | None, since: datetime.datetime
    ) -> tuple[Decimal, Decimal]:
        """(spent by the service since `since`, spent by the run so far)."""
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute(
                    "SELECT coalesce(sum(cost_usd) FILTER "
                    "(WHERE service = %s AND created_at >= %s), 0), "
                    "coalesce(sum(cost_usd) FILTER (WHERE run_id = %s), 0) FROM llm_calls "
                    "WHERE (service = %s AND created_at >= %s) OR run_id = %s",
                    (service, since, run_id, service, since, run_id),
                )
            ).fetchone()
        day, run = row if row is not None else (0, 0)  # an aggregate always returns one row
        return Decimal(day), Decimal(run)

    async def record(self, call: CallRecord) -> UUID:
        r = call.response
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute(
                    "INSERT INTO llm_calls (trace_id, service, task, prompt_version, tier, model, "
                    "location, mode, entity_type, entity_id, run_id, student_ref, attempt, "
                    "input_tokens, cached_tokens, output_tokens, thinking_tokens, latency_ms, "
                    "finish_reason, status, price_id, cost_usd, cache_key) VALUES (%s, %s, %s, "
                    "%s, %s, %s, %s, 'live', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, "
                    "%s, %s, %s) RETURNING call_id",
                    (
                        call.trace_id,
                        call.service,
                        call.task,
                        call.prompt_version,
                        call.tier,
                        call.model,
                        call.location,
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
