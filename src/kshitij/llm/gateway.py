"""The gateway (baseline §4.1 rule 5, §7, §9.1): route, check budget, call with resilience,
interpret the finish reason, validate, and write one ledger row per attempt. It also owns
explicit context caches (B04b); batch jobs are in `batch.py` and share its routes, budget
and breakers."""

import datetime
import hashlib
import json
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Any

from opentelemetry import trace
from pydantic import BaseModel, ValidationError

from kshitij.kernel.events import breaker_moved, emit
from kshitij.llm.ledger import CallRecord, ContextCache, Decision, LedgerStore
from kshitij.llm.prompts import Prompt, load_prompt
from kshitij.llm.routing import Route, ThinkingLevel, Tier
from kshitij.llm.types import (
    BLOCKED_REASONS,
    BudgetExceeded,
    CacheTooSmall,
    CacheUnavailable,
    CachingUnsupported,
    ConverseRequest,
    ConverseResponse,
    Document,
    LlmError,
    ModelBlocked,
    OutputTruncated,
    Provider,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    SchemaInvalid,
    ToolCall,
    ToolSpec,
    Turn,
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
# Vertex refuses smaller explicit caches on Gemini 3 and 4 models (checked 25 Nov 2026).
MIN_CACHE_TOKENS = 4096
DEFAULT_CACHE_TTL = 3600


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
    cache: ContextCache | None = None  # an explicit context cache the prompt continues
    documents: tuple[Document, ...] = ()  # files the model reads before the prompt (B12)
    thinking_level: ThinkingLevel | None = None  # overrides the tier's for this call (B12)
    # Overrides TIMEOUT_SECONDS for this call; only build steps whose calls are known to run
    # long set it (v0.35: graph edges, 150 s). Not a cache input: it does not change output.
    timeout_seconds: float | None = None
    # Built-in tools the model may use (B24: "code_execution" for the §6.4 key verifier).
    # A cache input: the same prompt with a tool is a different call.
    builtin_tools: tuple[str, ...] = ()
    # Queue for a free slot of the tier instead of failing fast with BulkheadFull (B24: build
    # steps run many calls at once; a busy tier must slow them, not fail them). Live traffic
    # leaves it off. Not a cache input.
    wait_for_slot: bool = False
    # Skip the result cache's read, so the model is called again (v0.42: a faculty-rejected
    # draft re-run with new calls, not the cached answer). The first stored result still wins
    # the cache. Not a cache input.
    fresh: bool = False


BUDGET_LEVELS = (50, 80, 100)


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


@dataclass(frozen=True)
class ConverseCall:
    """A conversation step: the system prompt (a registered prompt), the turns so far, and
    the tools the model may call."""

    task: str
    version: str
    tier: Tier
    turns: tuple[Turn, ...]
    tools: tuple[ToolSpec, ...] = ()
    variables: dict[str, str] = field(default_factory=dict)
    entity_type: str | None = None
    entity_id: str | None = None
    student_ref: str | None = None


@dataclass(frozen=True)
class ConverseResult:
    call_id: Any
    text: str
    calls: tuple[ToolCall, ...]
    cost_usd: Decimal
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
        self._budget_told: tuple[datetime.date, int] | None = None

    def breaker(self, model: str, location: str) -> CircuitBreaker:
        name = f"{model}@{location}"
        if name not in self.breakers:
            self.breakers[name] = CircuitBreaker(
                name, self.breaker_policy, is_failure=retryable, on_transition=breaker_moved
            )
        return self.breakers[name]

    async def generate(self, call: Call) -> Result:
        route = self.routes[call.tier]
        prompt = load_prompt(call.task, call.version)
        await self.ledger.register_prompt(prompt)
        text = prompt.render(call.variables)
        if call.cache is not None:
            self._check_cache(call.cache, route)
        route = effective(route, call)
        key = cache_key(
            route, prompt, text, json_schema(call.schema), call.cache, call.documents,
            call.builtin_tools,
        )  # fmt: skip
        base = self._record(call, route, prompt, key)

        hit = None if call.fresh else await self.ledger.cached(key)
        if hit is not None:
            call_id = await self.ledger.record(base(self.primary, 0, "cache_hit"))
            return Result(
                call_id, route.model, self.primary, hit.text, hit.data, Decimal(0), True, 0
            )

        await self.check_budget(call.run_id, call.run_cap_usd, base(self.primary, 0, "budget_stop"))
        try:
            outcome = await self._attempts(call, route, text, base, self.primary)
        except CircuitOpen as exc:
            await self._route_decision(call, route, exc)
            if self.fallback is None:
                raise
            outcome = await self._attempts(call, route, text, base, self.fallback)
        if outcome.error is not None:
            outcome.error.call_id = outcome.call_id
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

    async def converse(self, call: ConverseCall) -> ConverseResult:
        """One model step of a conversation with tools (B32): the same budget, breaker,
        bulkhead, retry and ledger as `generate`, never cached (every turn is new)."""
        route = self.routes[call.tier]
        prompt = load_prompt(call.task, call.version)
        await self.ledger.register_prompt(prompt)
        base = self.recorder(
            prompt,
            call.tier,
            route.model,
            entity_type=call.entity_type,
            entity_id=call.entity_id,
            student_ref=call.student_ref,
            cache_key=None,
        )
        await self.check_budget(None, None, base(self.primary, 0, "budget_stop"))

        def request(location: str) -> ConverseRequest:
            return ConverseRequest(
                route.model,
                location,
                prompt.render(call.variables),
                call.turns,
                call.tools,
                route.thinking_level,
                route.max_output_tokens,
            )

        async def at(location: str) -> _Attempt:
            ask = request(location)
            return await self._loop(
                call.tier,
                route,
                location,
                base,
                lambda: self.provider.converse(ask),
                lambda response: evaluate(response, None, route),
            )

        try:
            outcome = await at(self.primary)
        except CircuitOpen:
            if self.fallback is None:
                raise
            outcome = await at(self.fallback)
        if outcome.error is not None:
            raise outcome.error
        response = outcome.response
        calls = response.calls if isinstance(response, ConverseResponse) else ()
        return ConverseResult(
            outcome.call_id, response.text, calls, outcome.record.cost, outcome.record.attempt
        )

    def _record(
        self, call: Call, route: Route, prompt: Prompt, key: str | None
    ) -> Callable[..., CallRecord]:
        return self.recorder(
            prompt,
            call.tier,
            route.model,
            run_id=call.run_id,
            entity_type=call.entity_type,
            entity_id=call.entity_id,
            student_ref=call.student_ref,
            cache_key=key,
        )

    def recorder(
        self, prompt: Prompt, tier: str, model: str, **common: Any
    ) -> Callable[..., CallRecord]:
        """A ledger-row factory with the fields every row of one call shares."""
        context = trace.get_current_span().get_span_context()
        trace_id = format(context.trace_id, "032x") if context.is_valid else None

        def make(location: str, attempt: int, status: str, **fields: Any) -> CallRecord:
            return CallRecord(
                service=self.service,
                task=prompt.task,
                prompt_version=prompt.version,
                tier=tier,
                model=model,
                location=location,
                attempt=attempt,
                status=status,
                trace_id=trace_id,
                **common,
                **fields,
            )

        return make

    async def check_budget(
        self,
        run_id: str | None,
        run_cap_usd: Decimal | None,
        refusal: CallRecord,
        estimate: Decimal = Decimal(0),
    ) -> None:
        """§7.3: stop before the call, not after; the refusal itself is a ledger row.

        A live call is refused once a cap is reached. Work with a known worst case (a batch
        job, a context cache) is refused if that worst case would take it past the cap.
        """
        now = self.today()
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        day, run = await self.ledger.spent(self.service, run_id, midnight)

        self._tell_budget(now.date(), day)

        def over(spent: Decimal, cap: Decimal) -> bool:
            return spent >= cap or (estimate > 0 and spent + estimate > cap)

        breach = None
        if over(day, self.daily_cap_usd):
            breach = BudgetExceeded(f"{self.service} daily", self.daily_cap_usd, day + estimate)
        elif run_cap_usd is not None and over(run, run_cap_usd):
            breach = BudgetExceeded(f"run {run_id}", run_cap_usd, run + estimate)
        if breach is not None:
            call_id = await self.ledger.record(refusal)
            await self.ledger.record_decision(
                Decision(
                    kind="budget_stop",
                    entity_type=refusal.entity_type or "llm_call",
                    entity_id=refusal.entity_id or str(call_id),
                    outcome="refused",
                    reason=str(breach),
                    alternatives={
                        "cap": breach.cap,
                        "limit_usd": str(breach.limit),
                        "spent_usd": str(breach.spent),
                        "estimate_usd": str(estimate),
                    },
                    prompt_version=refusal.prompt_version,
                    call_id=call_id,
                    trace_id=refusal.trace_id,
                )
            )
            raise breach

    def _tell_budget(self, day: datetime.date, spent: Decimal) -> None:
        """§7.3's 50%, 80% and 100% warnings: each once a day from each instance."""
        cap = self.daily_cap_usd  # may be zero: nothing may be spent
        reached = max((level for level in BUDGET_LEVELS if spent * 100 >= cap * level), default=0)
        told = self._budget_told[1] if self._budget_told and self._budget_told[0] == day else 0
        if reached > told:
            self._budget_told = (day, reached)
            emit("budget", service=self.service, percent=reached,
                 spent_usd=float(spent), cap_usd=float(cap))  # fmt: skip

    async def _route_decision(self, call: Call, route: Route, exc: CircuitOpen) -> None:
        """§9.2 model_route: written only when routing departs from the plan (decision 2)."""
        context = trace.get_current_span().get_span_context()
        await self.ledger.record_decision(
            Decision(
                kind="model_route",
                entity_type=call.entity_type or "task",
                entity_id=call.entity_id or f"{call.task}/{call.version}",
                outcome=f"fallback to {self.fallback}" if self.fallback else "refused",
                reason=f"circuit {exc.name} is open",
                alternatives={
                    "tier": call.tier,
                    "model": route.model,
                    "primary": self.primary,
                    "fallback": self.fallback,
                    "breaker": "open",
                    "retry_after_s": round(exc.retry_after, 1),
                },
                prompt_version=call.version,
                trace_id=format(context.trace_id, "032x") if context.is_valid else None,
            )
        )

    # --- explicit context caches (B04b) --------------------------------------------------

    def _check_cache(self, cache: ContextCache, route: Route) -> None:
        if cache.model != route.model:
            raise CacheUnavailable(
                f"cache {cache.cache_id} is for {cache.model}, not {route.model}"
            )
        if cache.expires_at <= self.today():
            raise CacheUnavailable(f"cache {cache.cache_id} expired at {cache.expires_at}")

    async def create_cache(
        self,
        task: str,
        version: str,
        tier: Tier,
        variables: dict[str, str],
        ttl_seconds: int = DEFAULT_CACHE_TTL,
        run_id: str | None = None,
        run_cap_usd: Decimal | None = None,
    ) -> ContextCache:
        """Cache a rendered prompt as the shared prefix of later calls on the same tier.

        Writing bills as input; storage for the whole TTL is charged at creation, so the
        budget guard never under-counts (B04b decision 4).
        """
        if ttl_seconds < 60:
            raise CacheUnavailable("a context cache must live at least 60 seconds")
        route = self.routes[tier]
        location = self.primary
        price = await self.ledger.price(route.model, location, self.today().date())
        if price.cache_storage_per_mtok_hour is None:
            raise CachingUnsupported(f"{route.model} offers no explicit context caching")
        prompt = load_prompt(task, version)
        await self.ledger.register_prompt(prompt)
        text = prompt.render(variables)
        base = self.recorder(prompt, tier, route.model, run_id=run_id)

        tokens = await self.provider.count_tokens(route.model, location, text)
        if tokens < MIN_CACHE_TOKENS:
            raise CacheTooSmall(tokens, MIN_CACHE_TOKENS)
        estimate = price.cost(ProviderResponse("", "", tokens, 0, 0, 0)) + price.storage_cost(
            tokens, ttl_seconds
        )
        await self.check_budget(run_id, run_cap_usd, base(location, 0, "budget_stop"), estimate)

        started = time.perf_counter()
        handle = await self.breaker(route.model, location).call(
            lambda: with_timeout(
                route.model,
                self.timeout_seconds,
                lambda: self.provider.create_cache(route.model, location, text, ttl_seconds),
            )
        )
        written = ProviderResponse("", "CACHE_CREATED", handle.tokens, 0, 0, 0)
        call_id = await self.ledger.record(
            base(
                location,
                1,
                "cache_create",
                response=written,
                price=price,
                latency_ms=_ms(started),
                storage_cost=price.storage_cost(handle.tokens, ttl_seconds),
            )
        )
        cache = ContextCache(
            uuid.uuid4(),
            handle.name,
            prompt.task,
            prompt.version,
            tier,
            route.model,
            location,
            hashlib.sha256(text.encode()).hexdigest(),
            handle.tokens,
            handle.expires_at,
        )
        await self.ledger.record_cache(self.service, cache, call_id)
        return cache

    async def extend_cache(self, cache: ContextCache, ttl_seconds: int) -> ContextCache:
        """Give the cache `ttl_seconds` more from now; the added storage is charged now."""
        if ttl_seconds < 60:
            raise CacheUnavailable("a context cache must live at least 60 seconds")
        if cache.expires_at <= self.today():
            raise CacheUnavailable(f"cache {cache.cache_id} expired at {cache.expires_at}")
        price = await self.ledger.price(cache.model, cache.location, self.today().date())
        prompt = load_prompt(cache.task, cache.version)
        base = self.recorder(prompt, cache.tier, cache.model)
        expires = await self.provider.update_cache(cache.location, cache.provider_name, ttl_seconds)
        added = max(0, round((expires - cache.expires_at).total_seconds()))
        await self.ledger.record(
            base(
                cache.location,
                1,
                "cache_extend",
                response=ProviderResponse("", "CACHE_EXTENDED", 0, 0, 0, 0),
                price=price,
                storage_cost=price.storage_cost(cache.tokens, added),
            )
        )
        extended = replace(cache, expires_at=expires)
        await self.ledger.cache_extended(extended)
        return extended

    async def delete_cache(self, cache: ContextCache) -> None:
        """Delete early; storage already charged is not refunded (B04b decision 4)."""
        await self.provider.delete_cache(cache.location, cache.provider_name)
        await self.ledger.cache_deleted(cache)

    async def _attempts(
        self, call: Call, route: Route, prompt: str, base: Callable[..., CallRecord], location: str
    ) -> _Attempt:
        request = ProviderRequest(
            route.model,
            location,
            prompt,
            json_schema(call.schema),
            route.thinking_level,
            route.max_output_tokens,
            call.cache.provider_name if call.cache else None,
            call.documents,
            call.builtin_tools,
        )
        return await self._loop(
            call.tier,
            route,
            location,
            base,
            lambda: self.provider.generate(request),
            lambda response: evaluate(response, call.schema, route),
            call.timeout_seconds,
            call.wait_for_slot,
        )

    async def _loop(
        self,
        tier: Tier,
        route: Route,
        location: str,
        base: Callable[..., CallRecord],
        send: Callable[[], Awaitable[ProviderResponse]],
        check: Callable[[ProviderResponse], tuple[str, Any, LlmError | None]],
        timeout_seconds: float | None = None,
        wait_for_slot: bool = False,
    ) -> _Attempt:
        """Retry (outermost) → bulkhead → breaker → timeout → provider, at one location."""
        timeout = timeout_seconds or self.timeout_seconds
        price = await self.ledger.price(route.model, location, self.today().date())
        breaker = self.breaker(route.model, location)
        bulkhead = self.bulkheads[tier]
        attempts = 0

        async def attempt() -> _Attempt:
            nonlocal attempts
            attempts += 1
            started = time.perf_counter()
            try:
                response = await with_timeout(route.model, timeout, send)
            except (TimedOut, ProviderError) as exc:
                status = "timeout" if isinstance(exc, TimedOut) else "error"
                await self.ledger.record(base(location, attempts, status, latency_ms=_ms(started)))
                raise
            status, data, error = check(response)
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

        return await retry(
            lambda: bulkhead.call(guarded, wait=wait_for_slot), self.retry_policy, retryable
        )


# Keywords Vertex's response schema rejects with a bare 400 INVALID_ARGUMENT (seen live on
# the B10 graph schemas, 4 Dec 2026). They are dropped from what the model is sent only: the
# reply is still validated against the full Pydantic model, so the bound still holds.
UNSUPPORTED_SCHEMA_KEYWORDS = frozenset({"maxItems"})


def json_schema(schema: type[BaseModel] | dict[str, Any] | None) -> dict[str, Any] | None:
    if schema is None:
        return None
    raw = schema if isinstance(schema, dict) else schema.model_json_schema()
    sent: dict[str, Any] = _for_provider(raw)
    return sent


def _for_provider(node: Any, names: bool = False) -> Any:
    """Drop the unsupported keywords at every level; under `properties` and `$defs` the keys
    are field and model names, so they are kept whatever they are called."""
    if isinstance(node, dict):
        return {
            k: _for_provider(v, names=k in ("properties", "$defs") and not names)
            for k, v in node.items()
            if names or k not in UNSUPPORTED_SCHEMA_KEYWORDS
        }
    if isinstance(node, list):
        return [_for_provider(v) for v in node]
    return node


def effective(route: Route, call: Call) -> Route:
    """The tier's route with this call's thinking level, if it sets one."""
    if call.thinking_level is None or call.thinking_level == route.thinking_level:
        return route
    return route.model_copy(update={"thinking_level": call.thinking_level})


def cache_key(
    route: Route,
    prompt: Prompt,
    text: str,
    schema: dict[str, Any] | None,
    context: ContextCache | None = None,
    documents: tuple[Document, ...] = (),
    builtin_tools: tuple[str, ...] = (),
) -> str:
    """hash(model, prompt version, inputs) per §6.2; settings that change output are inputs,
    and so is the content of an explicit cache the prompt continues, and of every document."""
    material: dict[str, Any] = {
        "model": route.model,
        "prompt": [prompt.task, prompt.version, prompt.sha256],
        "text": text,
        "schema": schema,
        "thinking": route.thinking_level,
        "max_output_tokens": route.max_output_tokens,
        "context": context.content_sha256 if context else None,
    }
    if documents:  # keys of calls without documents are unchanged
        material["documents"] = [[d.mime_type, d.sha256] for d in documents]
    if builtin_tools:  # likewise for calls without tools
        material["builtin_tools"] = sorted(builtin_tools)
    return hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()


def evaluate(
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
