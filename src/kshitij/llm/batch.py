"""Batch API jobs (baseline §4.2, §7, §9.1; B04b): submit, poll, collect, resubmit once.

A job is one task, prompt version and tier over many items. Items already in the result
cache are answered at once and never sent. The worst case of the rest (input estimated from
characters, output at the tier's cap, at batch rates) is reserved against the budget before
the job is sent and released when its results are collected (B04b decision 3).

States: pending → queued → running → succeeded | partially_succeeded | failed | cancelled |
expired; then collected. Items that came back with an error (or not at all) are resubmitted
once as a child job; anything still failing is left `error` for the caller to send to the
live path or the human queue (B04b decision 5). Blocked, truncated and schema-invalid output
is never resubmitted: the same request would give the same answer (§7.1).
"""

import json
import logging
import uuid
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Any
from uuid import UUID

from kshitij.llm.gateway import Gateway, cache_key, evaluate, retryable
from kshitij.llm.ledger import MILLION, CallRecord, Pool, Price
from kshitij.llm.prompts import load_prompt
from kshitij.llm.routing import Route, Tier
from kshitij.llm.types import (
    TERMINAL_BATCH_STATES,
    BatchInvalid,
    BatchNotFound,
    BatchState,
    LlmError,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
)
from kshitij.resilience import CircuitOpen

log = logging.getLogger(__name__)
MAX_ITEMS = 10_000  # per job through the API; Vertex allows 200,000
CHARS_PER_TOKEN_FLOOR = 3  # a deliberately low ratio, so the input estimate errs high


@dataclass(frozen=True)
class BatchItem:
    key: str
    variables: dict[str, str] = field(default_factory=dict)
    entity_type: str | None = None
    entity_id: str | None = None


@dataclass(frozen=True)
class ItemView:
    key: str
    status: str
    text: str | None
    data: Any
    error: str | None
    cost_usd: Decimal


@dataclass(frozen=True)
class BatchView:
    batch_id: UUID
    parent_batch_id: UUID | None
    child_batch_id: UUID | None
    state: BatchState
    collected: bool
    task: str
    prompt_version: str
    tier: str
    model: str
    location: str
    reserved_usd: Decimal
    cost_usd: Decimal
    counts: dict[str, int]
    items: list[ItemView]


@dataclass(frozen=True)
class _Batch:
    batch_id: UUID
    parent_batch_id: UUID | None
    task: str
    version: str
    tier: Tier
    model: str
    location: str
    run_id: str | None
    schema: dict[str, Any] | None
    job: str | None
    state: BatchState
    collected: bool


@dataclass(frozen=True)
class _Item:
    key: str
    label: str
    prompt: str
    cache_key: str
    entity_type: str | None
    entity_id: str | None


class Batches:
    def __init__(self, gateway: Gateway, pool: Pool) -> None:
        self.gateway = gateway
        self.pool = pool

    # --- submit --------------------------------------------------------------------------

    async def submit(
        self,
        task: str,
        version: str,
        tier: Tier,
        items: list[BatchItem],
        schema: dict[str, Any] | None = None,
        run_id: str | None = None,
        run_cap_usd: Decimal | None = None,
    ) -> BatchView:
        keys = [item.key for item in items]
        if not items or len(items) > MAX_ITEMS:
            raise BatchInvalid(f"a batch takes 1 to {MAX_ITEMS} items, not {len(items)}")
        if len(set(keys)) != len(keys):
            raise BatchInvalid("item keys must be unique within a batch")
        route = self.gateway.routes[tier]
        prompt = load_prompt(task, version)
        await self.gateway.ledger.register_prompt(prompt)
        rendered = [
            _Item(
                item.key,
                f"i{n}",
                text := prompt.render(item.variables),
                cache_key(route, prompt, text, schema),
                item.entity_type,
                item.entity_id,
            )
            for n, item in enumerate(items)
        ]
        return await self._submit(task, version, tier, route, rendered, schema, run_id, run_cap_usd)

    async def _submit(
        self,
        task: str,
        version: str,
        tier: Tier,
        route: Route,
        items: list[_Item],
        schema: dict[str, Any] | None,
        run_id: str | None,
        run_cap_usd: Decimal | None,
        parent: UUID | None = None,
    ) -> BatchView:
        location = self.gateway.primary
        price = await self.gateway.ledger.price(
            route.model, location, self.gateway.today().date(), "batch"
        )
        prompt = load_prompt(task, version)
        base = self.gateway.recorder(prompt, tier, route.model, run_id=run_id, mode="batch")

        hits = {}
        for item in items:
            hit = await self.gateway.ledger.cached(item.cache_key)
            if hit is not None:
                hits[item.key] = hit
        to_send = [item for item in items if item.key not in hits]
        reserve = sum((_worst_case(item, route, price) for item in to_send), Decimal(0))
        refusal = base(location, 0, "budget_stop")
        await self.gateway.check_budget(run_id, run_cap_usd, refusal, reserve)

        batch_id = uuid.uuid4()
        async with self.pool.connection() as conn, conn.transaction():
            await conn.execute(
                "INSERT INTO llm_batches (batch_id, parent_batch_id, service, task, "
                "prompt_version, tier, model, location, run_id, response_schema, state, "
                "reserved_usd) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending', %s)",
                (
                    batch_id,
                    parent,
                    self.gateway.service,
                    task,
                    version,
                    tier,
                    route.model,
                    location,
                    run_id,
                    json.dumps(schema) if schema is not None else None,
                    reserve,
                ),
            )
            for item in items:
                await conn.execute(
                    "INSERT INTO llm_batch_items (batch_id, item_key, label, prompt, cache_key, "
                    "entity_type, entity_id, status) VALUES (%s, %s, %s, %s, %s, %s, %s, "
                    "'pending')",
                    (
                        batch_id,
                        item.key,
                        item.label,
                        item.prompt,
                        item.cache_key,
                        item.entity_type,
                        item.entity_id,
                    ),
                )
        for item in items:
            if item.key in hits:
                hit = hits[item.key]
                call_id = await self.gateway.ledger.record(
                    _for_item(base(location, 0, "cache_hit", batch_id=batch_id), item)
                )
                await self._item_done(batch_id, item.key, "cache_hit", call_id, hit.text, hit.data)

        if not to_send:
            await self._set_state(batch_id, "succeeded")
            return await self.refresh(batch_id)
        requests = {item.label: _request(item, route, schema, location) for item in to_send}
        breaker = self.gateway.breaker(route.model, location)
        try:
            job = await breaker.call(
                lambda: self.gateway.provider.submit_batch(
                    str(batch_id), route.model, location, requests
                )
            )
        except Exception as exc:  # the job never started: release the reservation
            await self._set_state(batch_id, "failed", error=str(exc), collected=True)
            raise
        async with self.pool.connection() as conn:
            await conn.execute(
                "UPDATE llm_batches SET provider_job = %s, state = 'queued', updated_at = now() "
                "WHERE batch_id = %s",
                (job, batch_id),
            )
        return await self.view(batch_id)

    # --- poll and collect ----------------------------------------------------------------

    async def refresh(self, batch_id: UUID) -> BatchView:
        """Poll the job once; collect its results the first time it is seen finished."""
        batch = await self._batch(batch_id)
        if batch.collected:
            return await self.view(batch_id)
        state = batch.state
        if batch.job is not None and state not in TERMINAL_BATCH_STATES:
            state = await self.gateway.provider.batch_state(batch.location, batch.job)
            await self._set_state(batch_id, state)
        if state in TERMINAL_BATCH_STATES:
            await self._collect(batch)
        return await self.view(batch_id)

    async def _collect(self, batch: _Batch) -> None:
        route = self.gateway.routes[batch.tier]
        pending = await self._pending(batch.batch_id)
        results: dict[str, ProviderResponse | ProviderError] = {}
        if batch.job is not None and pending:
            requests = {
                item.label: _request(item, route, batch.schema, batch.location) for item in pending
            }
            results = await self.gateway.provider.batch_results(batch.location, batch.job, requests)
        price = await self.gateway.ledger.price(
            batch.model, batch.location, self.gateway.today().date(), "batch"
        )
        prompt = load_prompt(batch.task, batch.version)
        base = self.gateway.recorder(
            prompt, batch.tier, batch.model, run_id=batch.run_id, mode="batch"
        )

        failed: list[_Item] = []
        for item in pending:
            outcome = results.get(item.label)
            if not isinstance(outcome, ProviderResponse):
                error = str(outcome) if outcome is not None else "no result in the batch output"
                row = base(batch.location, 1, "error", batch_id=batch.batch_id)
                call_id = await self.gateway.ledger.record(_for_item(row, item))
                if outcome is None or retryable(outcome):
                    failed.append(item)
                await self._item_done(batch.batch_id, item.key, "error", call_id, error=error)
                continue
            status, data, problem = evaluate(outcome, batch.schema, route)
            row = base(
                batch.location,
                1,
                status,
                batch_id=batch.batch_id,
                response=outcome,
                price=price,
                cache_key=item.cache_key,
            )
            call_id = await self.gateway.ledger.record(_for_item(row, item))
            if status == "ok":
                await self.gateway.ledger.store_result(item.cache_key, call_id, outcome.text, data)
            await self._item_done(
                batch.batch_id,
                item.key,
                status,
                call_id,
                outcome.text,
                data,
                str(problem) if problem else None,
            )

        await self._set_state(batch.batch_id, batch.state, collected=True, keep_state=True)
        if failed and batch.parent_batch_id is None:
            await self._resubmit(batch, route, failed)

    async def _resubmit(self, batch: _Batch, route: Route, failed: list[_Item]) -> None:
        """§7: failed items go once more as a child job. If even that is refused (budget,
        open breaker), they stay `error` and the reason is kept on the parent."""
        try:
            await self._submit(
                batch.task,
                batch.version,
                batch.tier,
                route,
                failed,
                batch.schema,
                batch.run_id,
                None,
                parent=batch.batch_id,
            )
        except (LlmError, CircuitOpen) as exc:
            log.warning("batch %s: resubmission refused: %s", batch.batch_id, exc)
            await self._set_state(
                batch.batch_id, batch.state, error=f"resubmission refused: {exc}", keep_state=True
            )
            return
        async with self.pool.connection() as conn:
            await conn.execute(
                "UPDATE llm_batch_items SET status = 'resubmitted' "
                "WHERE batch_id = %s AND item_key = ANY(%s)",
                (batch.batch_id, [item.key for item in failed]),
            )

    # --- reading -------------------------------------------------------------------------

    async def view(self, batch_id: UUID) -> BatchView:
        batch = await self._batch(batch_id)
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT i.item_key, i.status, i.text, i.data, i.error, "
                    "coalesce(c.cost_usd, 0) FROM llm_batch_items i "
                    "LEFT JOIN llm_calls c ON c.call_id = i.call_id "
                    "WHERE i.batch_id = %s ORDER BY i.label",
                    (batch_id,),
                )
            ).fetchall()
            totals = await (
                await conn.execute(
                    "SELECT b.reserved_usd, (SELECT coalesce(sum(cost_usd), 0) FROM llm_calls "
                    "WHERE batch_id = b.batch_id), (SELECT batch_id FROM llm_batches "
                    "WHERE parent_batch_id = b.batch_id) FROM llm_batches b WHERE batch_id = %s",
                    (batch_id,),
                )
            ).fetchone()
        if totals is None:  # pragma: no cover - _batch() found the row a moment ago
            raise BatchNotFound(f"no batch {batch_id}")
        items = [ItemView(r[0], r[1], r[2], r[3], r[4], usd(r[5])) for r in rows]
        counts: dict[str, int] = {}
        for item in items:
            counts[item.status] = counts.get(item.status, 0) + 1
        return BatchView(
            batch.batch_id,
            batch.parent_batch_id,
            totals[2],
            batch.state,
            batch.collected,
            batch.task,
            batch.version,
            batch.tier,
            batch.model,
            batch.location,
            usd(totals[0]),
            usd(totals[1]),
            counts,
            sorted(items, key=lambda i: i.key),
        )

    async def _batch(self, batch_id: UUID) -> _Batch:
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute(
                    "SELECT batch_id, parent_batch_id, task, prompt_version, tier, model, "
                    "location, run_id, response_schema, provider_job, state, "
                    "collected_at IS NOT NULL FROM llm_batches WHERE batch_id = %s "
                    "AND service = %s",
                    (batch_id, self.gateway.service),
                )
            ).fetchone()
        if row is None:
            raise BatchNotFound(f"no batch {batch_id}")
        return _Batch(*row)

    async def _pending(self, batch_id: UUID) -> list[_Item]:
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT item_key, label, prompt, cache_key, entity_type, entity_id "
                    "FROM llm_batch_items WHERE batch_id = %s AND status = 'pending' "
                    "ORDER BY label",
                    (batch_id,),
                )
            ).fetchall()
        return [_Item(*row) for row in rows]

    async def _item_done(
        self,
        batch_id: UUID,
        key: str,
        status: str,
        call_id: UUID,
        text: str | None = None,
        data: Any = None,
        error: str | None = None,
    ) -> None:
        async with self.pool.connection() as conn:
            await conn.execute(
                "UPDATE llm_batch_items SET status = %s, call_id = %s, text = %s, data = %s, "
                "error = %s WHERE batch_id = %s AND item_key = %s",
                (
                    status,
                    call_id,
                    text,
                    json.dumps(data) if data is not None else None,
                    error,
                    batch_id,
                    key,
                ),
            )

    async def _set_state(
        self,
        batch_id: UUID,
        state: BatchState,
        error: str | None = None,
        collected: bool = False,
        keep_state: bool = False,
    ) -> None:
        """Collected releases the reservation: the real costs are ledger rows by then."""
        async with self.pool.connection() as conn:
            await conn.execute(
                "UPDATE llm_batches SET state = CASE WHEN %s THEN state ELSE %s END, "
                "error = coalesce(%s, error), updated_at = now(), "
                "collected_at = CASE WHEN %s THEN now() ELSE collected_at END, "
                "reserved_usd = CASE WHEN %s THEN 0 ELSE reserved_usd END WHERE batch_id = %s",
                (keep_state, state, error, collected, collected, batch_id),
            )


def usd(amount: Decimal) -> Decimal:
    """Drop the column's trailing zeros so $0 reads as 0, not 0E-8."""
    value = Decimal(amount)
    return value.quantize(Decimal(1)) if value == value.to_integral() else value.normalize()


def _request(
    item: _Item, route: Route, schema: dict[str, Any] | None, location: str
) -> ProviderRequest:
    return ProviderRequest(
        route.model,
        location,
        item.prompt,
        schema,
        route.thinking_level,
        route.max_output_tokens,
    )


def _worst_case(item: _Item, route: Route, price: Price) -> Decimal:
    input_tokens = len(item.prompt) // CHARS_PER_TOKEN_FLOOR + 1
    total = input_tokens * price.input_per_mtok + route.max_output_tokens * price.output_per_mtok
    return total / MILLION


def _for_item(record: CallRecord, item: _Item) -> CallRecord:
    return replace(
        record, entity_type=item.entity_type, entity_id=item.entity_id, cache_key=item.cache_key
    )
