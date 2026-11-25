"""What model calls cost (baseline §9.1; B06), straight from `llm_calls`.

Every figure is a sum over ledger rows, so the API can always be checked against raw SQL:
- failed: rows whose status is a failure (their cost is spend that produced nothing usable);
- retries: rows after the first attempt;
- thinking: thinking tokens at the row's output rate;
- cache savings: what the original call cost, for each row answered from the result cache.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

from kshitij.explain.window import Window, decode_cursor, encode_cursor
from kshitij.llm.ledger import Pool

FAILED = ("error", "timeout", "schema_invalid", "truncated", "blocked")
MAX_PAGE = 500

# Dimension name -> the SQL expression it groups by. Only these names reach SQL.
Dimension = Literal[
    "day",
    "service",
    "task",
    "model",
    "tier",
    "mode",
    "location",
    "status",
    "run",
    "entity_type",
    "prompt_version",
    "student",
]
DIMENSIONS: dict[str, str] = {
    "day": "to_char(c.created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD')",
    "service": "c.service",
    "task": "c.task",
    "model": "c.model",
    "tier": "c.tier",
    "mode": "c.mode",
    "location": "c.location",
    "status": "c.status",
    "run": "c.run_id",
    "entity_type": "c.entity_type",
    "prompt_version": "c.prompt_version",
    "student": "c.student_ref",  # pseudonymous; admin only (B06 decision 4)
}

# The same aggregate for a whole window or for each group.
TOTALS = """
  count(*) AS calls,
  coalesce(sum(c.cost_usd), 0) AS cost_usd,
  coalesce(sum(c.input_tokens), 0) AS input_tokens,
  coalesce(sum(c.cached_tokens), 0) AS cached_tokens,
  coalesce(sum(c.output_tokens), 0) AS output_tokens,
  coalesce(sum(c.thinking_tokens), 0) AS thinking_tokens,
  coalesce(sum(c.thinking_tokens * p.output_per_mtok / 1000000), 0) AS thinking_usd,
  coalesce(sum(c.cost_usd) FILTER (WHERE c.status = ANY(%(failed)s)), 0) AS failed_usd,
  coalesce(sum(c.cost_usd) FILTER (WHERE c.attempt > 1), 0) AS retry_usd,
  count(*) FILTER (WHERE c.status = 'cache_hit') AS cache_hits,
  coalesce(sum(o.cost_usd) FILTER (WHERE c.status = 'cache_hit'), 0) AS saved_usd
"""
FROM = """
FROM llm_calls c
LEFT JOIN model_prices p ON p.price_id = c.price_id
LEFT JOIN llm_results r ON c.status = 'cache_hit' AND r.cache_key = c.cache_key
LEFT JOIN llm_calls o ON o.call_id = r.call_id
WHERE c.created_at >= %(start)s AND c.created_at < %(end)s
  AND (%(service)s::text IS NULL OR c.service = %(service)s)
"""


@dataclass(frozen=True)
class Totals:
    calls: int
    cost_usd: Decimal
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    thinking_tokens: int
    thinking_usd: Decimal
    failed_usd: Decimal
    retry_usd: Decimal
    cache_hits: int
    saved_usd: Decimal


@dataclass(frozen=True)
class Group:
    key: str | None
    totals: Totals


@dataclass(frozen=True)
class CallLine:
    call_id: Any
    created_at: Any
    service: str
    task: str
    model: str
    status: str
    attempt: int
    input_tokens: int
    output_tokens: int
    thinking_tokens: int
    cost_usd: Decimal


@dataclass(frozen=True)
class EstimateLine:
    estimate_id: str
    description: str
    unit: str
    estimate_usd: Decimal
    source: str
    brick: str
    units_seen: int
    actual_usd: Decimal | None  # per unit; None until a matching call exists
    ratio: Decimal | None  # actual / estimate


def _totals(row: Any) -> Totals:
    calls, cost, inp, cached, out, thinking, t_usd, f_usd, r_usd, hits, saved = row
    return Totals(
        int(calls),
        Decimal(cost),
        int(inp),
        int(cached),
        int(out),
        int(thinking),
        Decimal(t_usd).quantize(Decimal("0.00000001")),
        Decimal(f_usd),
        Decimal(r_usd),
        int(hits),
        Decimal(saved),
    )


class Costs:
    def __init__(self, pool: Pool) -> None:
        self.pool = pool

    def _params(self, window: Window, service: str | None) -> dict[str, Any]:
        return {
            "start": window.start,
            "end": window.end,
            "service": service,
            "failed": list(FAILED),
        }

    async def summary(self, window: Window, service: str | None = None) -> Totals:
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute(f"SELECT {TOTALS} {FROM}", self._params(window, service))
            ).fetchone()
        return _totals(row)

    async def by(
        self,
        dimension: Dimension,
        window: Window,
        service: str | None = None,
        limit: int = 100,
        cursor: str | None = None,
    ) -> tuple[list[Group], str | None]:
        """Groups by cost, largest first; the cursor is an offset into that order."""
        expression = DIMENSIONS[dimension]
        offset = int((decode_cursor(cursor) or {}).get("offset", 0))
        size = max(1, min(limit, MAX_PAGE))
        params = {**self._params(window, service), "limit": size + 1, "offset": offset}
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    f"SELECT {expression} AS key, {TOTALS} {FROM} "
                    "GROUP BY 1 ORDER BY cost_usd DESC, key NULLS LAST "
                    "LIMIT %(limit)s OFFSET %(offset)s",
                    params,
                )
            ).fetchall()
        groups = [Group(row[0], _totals(row[1:])) for row in rows[:size]]
        more = len(rows) > size
        return groups, encode_cursor({"offset": offset + size}) if more else None

    async def entity(
        self, entity_type: str, entity_id: str, limit: int = 100, cursor: str | None = None
    ) -> tuple[list[CallLine], Totals, str | None]:
        """Every call that produced a record, oldest first, with all-time totals."""
        after = decode_cursor(cursor)
        size = max(1, min(limit, MAX_PAGE))
        params: dict[str, Any] = {
            "t": entity_type,
            "i": entity_id,
            "at": after["at"] if after else None,
            "id": after["id"] if after else None,
            "limit": size + 1,
            "failed": list(FAILED),
        }
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT call_id, created_at, service, task, model, status, attempt, "
                    "input_tokens, output_tokens, thinking_tokens, cost_usd FROM llm_calls "
                    "WHERE entity_type = %(t)s AND entity_id = %(i)s "
                    "AND (%(at)s::timestamptz IS NULL "
                    "     OR (created_at, call_id) > (%(at)s, %(id)s::uuid)) "
                    "ORDER BY created_at, call_id LIMIT %(limit)s",
                    params,
                )
            ).fetchall()
            total = await (
                await conn.execute(
                    f"SELECT {TOTALS} FROM llm_calls c "  # noqa: S608 - fixed text
                    "LEFT JOIN model_prices p ON p.price_id = c.price_id "
                    "LEFT JOIN llm_results r ON c.status = 'cache_hit' "
                    "  AND r.cache_key = c.cache_key "
                    "LEFT JOIN llm_calls o ON o.call_id = r.call_id "
                    "WHERE c.entity_type = %(t)s AND c.entity_id = %(i)s",
                    params,
                )
            ).fetchone()
        lines = [CallLine(*row) for row in rows[:size]]
        more = len(rows) > size
        next_cursor = (
            encode_cursor({"at": lines[-1].created_at.isoformat(), "id": str(lines[-1].call_id)})
            if more
            else None
        )
        return lines, _totals(total), next_cursor

    async def estimates(self) -> list[EstimateLine]:
        """§9.1 estimate versus actual, over all time: cost per distinct entity of the
        estimate's type, counting calls whose task carries the estimate's prefix."""
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT e.estimate_id, e.description, e.unit, e.estimate_usd, e.source, "
                    "e.brick, count(DISTINCT c.entity_id), coalesce(sum(c.cost_usd), 0) "
                    "FROM cost_estimates e LEFT JOIN llm_calls c "
                    "  ON c.entity_type = e.entity_type AND c.entity_id IS NOT NULL "
                    "  AND starts_with(c.task, e.task_prefix) "
                    "GROUP BY e.estimate_id ORDER BY e.estimate_id"
                )
            ).fetchall()
        lines = []
        for estimate_id, description, unit, estimate, source, brick, units, spent in rows:
            actual = (Decimal(spent) / units).quantize(Decimal("0.00000001")) if units else None
            ratio = (
                (actual / Decimal(estimate)).quantize(Decimal("0.001"))
                if actual is not None and estimate
                else None
            )
            lines.append(
                EstimateLine(
                    estimate_id,
                    description,
                    unit,
                    Decimal(estimate),
                    source,
                    brick,
                    int(units),
                    actual,
                    ratio,
                )
            )
        return lines
