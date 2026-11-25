"""Gateway unit-test fixtures: an in-memory ledger priced like the real seed, and a fake
provider driven by a script."""

import datetime
import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import pytest

from kshitij.llm.fake import FakeProvider, json_response
from kshitij.llm.gateway import Gateway
from kshitij.llm.ledger import CachedResult, CallRecord, ContextCache, Decision, Price, endpoint_of
from kshitij.llm.prompts import Prompt
from kshitij.llm.routing import load_routing
from kshitij.llm.types import PriceMissing, PromptError, ProviderRequest, ProviderResponse
from kshitij.resilience import BreakerPolicy, RetryPolicy

D = Decimal
# (model, endpoint, valid_from, valid_to, input, output, cached): the 0006 seed, abridged.
PRICES = [
    ("gemini-3.8-flash", "global", "2026-11-22", "2027-01-01", D("0.75"), D("3.75"), D("0.075")),
    (
        "gemini-3.8-flash",
        "regional",
        "2026-11-22",
        "2027-01-01",
        D("0.825"),
        D("4.125"),
        D("0.0825"),
    ),
    ("gemini-3.8-flash", "regional", "2027-01-01", None, D("1.65"), D("8.25"), D("0.165")),
    ("gemini-3.5-flash-lite", "regional", "2026-11-22", None, D("0.33"), D("2.75"), D("0.033")),
    ("gemini-3.5-flash-lite", "global", "2026-11-22", None, D("0.30"), D("2.50"), D("0.03")),
    ("gemini-4-argon", "global", "2026-11-22", "2026-12-01", D("2.00"), D("10.00"), D("0.10")),
    ("gemini-embedding-001", "regional", "2026-11-22", None, D("0.15"), D(0), D(0)),
]
CACHE_STORAGE = {"gemini-3.8-flash": D("1.00"), "gemini-3.5-flash-lite": D("1.00")}
NOW = datetime.datetime(2026, 11, 25, 12, 0, tzinfo=datetime.UTC)


class MemoryLedger:
    def __init__(self) -> None:
        self.rows: list[tuple[uuid.UUID, CallRecord, datetime.datetime]] = []
        self.prompts: dict[tuple[str, str], str] = {}
        self.results: dict[str, CachedResult] = {}
        self.caches: dict[uuid.UUID, tuple[ContextCache, uuid.UUID, bool]] = {}
        self.decisions: list[Decision] = []
        self.now = NOW

    async def register_prompt(self, prompt: Prompt) -> None:
        known = self.prompts.setdefault((prompt.task, prompt.version), prompt.sha256)
        if known != prompt.sha256:
            raise PromptError(f"{prompt.task}/{prompt.version} changed after registration")

    async def price(
        self, model: str, location: str, on: datetime.date, mode: str = "live"
    ) -> Price:
        for i, (m, endpoint, start, end, inp, out, cached) in enumerate(PRICES):
            valid = datetime.date.fromisoformat(start) <= on and (
                end is None or on < datetime.date.fromisoformat(end)
            )
            if m == model and endpoint == endpoint_of(location) and valid and mode == "live":
                return Price(i + 1, inp, out, cached, CACHE_STORAGE.get(model))
        raise PriceMissing(f"no {mode} price for {model} at {location} on {on}")

    async def spent(
        self, service: str, run_id: str | None, since: datetime.datetime
    ) -> tuple[Decimal, Decimal]:
        day = sum((r.cost for _, r, at in self.rows if r.service == service and at >= since), D(0))
        run = sum((r.cost for _, r, _ in self.rows if run_id and r.run_id == run_id), D(0))
        return day, run

    async def record(self, call: CallRecord) -> uuid.UUID:
        call_id = uuid.uuid4()
        self.rows.append((call_id, call, self.now))
        return call_id

    async def cached(self, cache_key: str) -> CachedResult | None:
        return self.results.get(cache_key)

    async def store_result(self, cache_key: str, call_id: uuid.UUID, text: str, data: Any) -> None:
        self.results[cache_key] = CachedResult(call_id, text, data)

    async def record_cache(self, service: str, cache: ContextCache, call_id: uuid.UUID) -> None:
        self.caches[cache.cache_id] = (cache, call_id, False)

    async def cache_extended(self, cache: ContextCache) -> None:
        _, call_id, deleted = self.caches[cache.cache_id]
        self.caches[cache.cache_id] = (cache, call_id, deleted)

    async def cache_deleted(self, cache: ContextCache) -> None:
        current, call_id, _ = self.caches[cache.cache_id]
        self.caches[cache.cache_id] = (current, call_id, True)

    async def record_decision(self, decision: Decision) -> uuid.UUID:
        self.decisions.append(decision)
        return uuid.uuid4()

    def statuses(self) -> list[tuple[str, str]]:
        return [(r.status, r.location) for _, r, _ in self.rows]


class Script:
    """Plays back responses or exceptions in order, then repeats the last one."""

    def __init__(self, *outcomes: ProviderResponse | Exception) -> None:
        self.outcomes = list(outcomes) or [json_response({"answer": 5})]

    def __call__(self, request: ProviderRequest) -> ProviderResponse:
        outcome = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.fixture
def ledger() -> MemoryLedger:
    return MemoryLedger()


GatewayFactory = Callable[..., tuple[Gateway, FakeProvider]]


@pytest.fixture
def make_gateway(ledger: MemoryLedger) -> GatewayFactory:
    def make(
        *outcomes: ProviderResponse | Exception,
        script: Callable[[ProviderRequest], ProviderResponse] | None = None,
        fallback: str | None = "global",
        daily_cap: str = "25",
        breaker: BreakerPolicy | None = None,
        timeout: float = 60.0,
    ) -> tuple[Gateway, FakeProvider]:
        provider = FakeProvider(script or Script(*outcomes))
        provider.now = lambda: ledger.now
        gateway = Gateway(
            provider,
            ledger,
            load_routing(),
            "api-studio",
            Decimal(daily_cap),
            ("us-central1", fallback),
            retry_policy=RetryPolicy(attempts=3, base_delay=0.0, max_delay=0.0),
            breaker_policy=breaker,
            timeout_seconds=timeout,
            today=lambda: ledger.now,
        )
        return gateway, provider

    return make
