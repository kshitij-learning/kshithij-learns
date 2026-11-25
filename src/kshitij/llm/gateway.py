"""The gateway (baseline §4.1 rule 5, §7, §9.1): route, check budget, call with resilience,
interpret the finish reason, validate, and write one ledger row per attempt."""

import datetime
import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from opentelemetry import trace
from pydantic import BaseModel, ValidationError

from kshitij.llm.ledger import CallRecord, LedgerStore
from kshitij.llm.prompts import Prompt, load_prompt
from kshitij.llm.routing import Route, Tier
from kshitij.llm.types import (
    BLOCKED_REASONS,
    BudgetExceeded,
    LlmError,
    ModelBlocked,
    OutputTruncated,
    Provider,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    SchemaInvalid,
)
from kshitij.resilience import (
    BreakerPolicy,
    Bulkhead,
    CircuitBreaker,
    CircuitOpen,
    RetryPolicy,
    TimedOut,
    retry,
    with_timeout,
)

# §7.1 build-time policy: 60 s timeout, two retries on 429/5xx/timeouts only.
TIMEOUT_SECONDS = 60.0
RETRY = RetryPolicy(attempts=3, base_delay=1.0, max_delay=16.0)


def retryable(exc: Exception) -> bool:
    return isinstance(exc, TimedOut) or (isinstance(exc, ProviderError) and exc.retryable)


@dataclass(frozen=True)
class Call:
    task: str
    version: str
    tier: Tier
    variables: dict[str, str] = field(default_factory=dict)
    schema: type[BaseModel] | dict[str, Any] | None = None
    run_id: str | None = None
    run_cap_usd: Decimal | None = None
    entity_type: str | None = None
    entity_id: str | None = None
    student_ref: str | None = None


@dataclass(frozen=True)
class Result:
    call_id: Any
    model: str
    location: str
    text: str
    data: Any
    cost_usd: Decimal
    cached: bool
    attempts: int


@dataclass
class _Attempt:
    response: ProviderResponse
    record: CallRecord
    call_id: Any
    data: Any
    error: LlmError | None


class Gateway:
    def __init__(
        self,
        provider: Provider,
        ledger: LedgerStore,
        routes: dict[Tier, Route],
        service: str,
        daily_cap_usd: Decimal,
        locations: tuple[str, str | None],
        retry_policy: RetryPolicy = RETRY,
        breaker_policy: BreakerPolicy | None = None,
        timeout_seconds: float = TIMEOUT_SECONDS,
        today: Callable[[], datetime.datetime] = lambda: datetime.datetime.now(datetime.UTC),
    ) -> None:
        self.provider = provider
        self.ledger = ledger
        self.routes = routes
        self.service = service
        self.daily_cap_usd = daily_cap_usd
        self.primary, self.fallback = locations
        self.retry_policy = retry_policy
        self.breaker_policy = breaker_policy
        self.timeout_seconds = timeout_seconds
        self.today = today
        self.bulkheads = {tier: Bulkhead(tier, r.max_concurrent) for tier, r in routes.items()}
        self.breakers: dict[str, CircuitBreaker] = {}

    def breaker(self, model: str, location: str) -> CircuitBreaker:
        name = f"{model}@{location}"
        if name not in self.breakers:
            self.breakers[name] = CircuitBreaker(name, self.breaker_policy, is_failure=retryable)
        return self.breakers[name]

    async def generate(self, call: Call) -> Result:
        route = self.routes[call.tier]
        prompt = load_prompt(call.task, call.version)
        await self.ledger.register_prompt(prompt)
        text = prompt.render(call.variables)
        key = _cache_key(route, prompt, text, _json_schema(call.schema))
        base = self._record(call, route, prompt, key)

        hit = await self.ledger.cached(key)
        if hit is not None:
            call_id = await self.ledger.record(base(self.primary, 0, "cache_hit"))
            return Result(
                call_id, route.model, self.primary, hit.text, hit.data, Decimal(0), True, 0
            )

        await self._check_budget(call, base)
        try:
            outcome = await self._attempts(call, route, text, base, self.primary)
        except CircuitOpen:
            if self.fallback is None:
                raise
            outcome = await self._attempts(call, route, text, base, self.fallback)
        if outcome.error is not None:
            raise outcome.error
        await self.ledger.store_result(key, outcome.call_id, outcome.response.text, outcome.data)
        return Result(
            outcome.call_id,
            route.model,
            outcome.record.location,
            outcome.response.text,
            outcome.data,
            outcome.record.cost,
            False,
            outcome.record.attempt,
        )

    def _record(
        self, call: Call, route: Route, prompt: Prompt, key: str
    ) -> Callable[..., CallRecord]:
        context = trace.get_current_span().get_span_context()
        trace_id = format(context.trace_id, "032x") if context.is_valid else None

        def make(location: str, attempt: int, status: str, **fields: Any) -> CallRecord:
            return CallRecord(
                service=self.service,
                task=prompt.task,
                prompt_version=prompt.version,
                tier=call.tier,
                model=route.model,
                location=location,
                attempt=attempt,
                status=status,
                trace_id=trace_id,
                run_id=call.run_id,
                entity_type=call.entity_type,
                entity_id=call.entity_id,
                student_ref=call.student_ref,
                cache_key=key,
                **fields,
            )

        return make

    async def _check_budget(self, call: Call, base: Callable[..., CallRecord]) -> None:
        """§7.3: stop before the call, not after; the refusal itself is a ledger row."""
        now = self.today()
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        day, run = await self.ledger.spent(self.service, call.run_id, midnight)
        breach = None
        if day >= self.daily_cap_usd:
            breach = BudgetExceeded(f"{self.service} daily", self.daily_cap_usd, day)
        elif call.run_cap_usd is not None and run >= call.run_cap_usd:
            breach = BudgetExceeded(f"run {call.run_id}", call.run_cap_usd, run)
        if breach is not None:
            await self.ledger.record(base(self.primary, 0, "budget_stop"))
            raise breach

    async def _attempts(
        self, call: Call, route: Route, prompt: str, base: Callable[..., CallRecord], location: str
    ) -> _Attempt:
        """Retry (outermost) → bulkhead → breaker → timeout → provider, at one location."""
        price = await self.ledger.price(route.model, location, self.today().date())
        request = ProviderRequest(
            route.model,
            location,
            prompt,
            _json_schema(call.schema),
            route.thinking_level,
            route.max_output_tokens,
        )
        breaker = self.breaker(route.model, location)
        bulkhead = self.bulkheads[call.tier]
        attempts = 0

        async def attempt() -> _Attempt:
            nonlocal attempts
            attempts += 1
            started = time.perf_counter()
            try:
                response = await with_timeout(
                    route.model, self.timeout_seconds, lambda: self.provider.generate(request)
                )
            except (TimedOut, ProviderError) as exc:
                status = "timeout" if isinstance(exc, TimedOut) else "error"
                await self.ledger.record(base(location, attempts, status, latency_ms=_ms(started)))
                raise
            status, data, error = _evaluate(response, call.schema, route)
            record = base(
                location, attempts, status, response=response, latency_ms=_ms(started), price=price
            )
            return _Attempt(response, record, await self.ledger.record(record), data, error)

        async def guarded() -> _Attempt:
            try:
                return await breaker.call(attempt)
            except CircuitOpen:
                await self.ledger.record(base(location, attempts + 1, "circuit_open"))
                raise

        return await retry(lambda: bulkhead.call(guarded), self.retry_policy, retryable)


def _json_schema(schema: type[BaseModel] | dict[str, Any] | None) -> dict[str, Any] | None:
    if schema is None or isinstance(schema, dict):
        return schema
    return schema.model_json_schema()


def _cache_key(route: Route, prompt: Prompt, text: str, schema: dict[str, Any] | None) -> str:
    """hash(model, prompt version, inputs) per §6.2; settings that change output are inputs."""
    material = {
        "model": route.model,
        "prompt": [prompt.task, prompt.version, prompt.sha256],
        "text": text,
        "schema": schema,
        "thinking": route.thinking_level,
        "max_output_tokens": route.max_output_tokens,
    }
    return hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()


def _evaluate(
    response: ProviderResponse, schema: type[BaseModel] | dict[str, Any] | None, route: Route
) -> tuple[str, Any, LlmError | None]:
    """(ledger status, data, typed failure) for a response that arrived (§7.1)."""
    if response.finish_reason in BLOCKED_REASONS:
        return "blocked", None, ModelBlocked(response.finish_reason)
    if response.finish_reason == "MAX_TOKENS":
        return "truncated", None, OutputTruncated(route.max_output_tokens)
    if schema is None:
        return "ok", None, None
    try:
        data = json.loads(response.text)
        if isinstance(schema, type):
            data = schema.model_validate(data).model_dump(mode="json")
    except (json.JSONDecodeError, ValidationError) as exc:
        return "schema_invalid", None, SchemaInvalid(str(exc), response.text)
    return "ok", data, None


def _ms(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)
