"""Resilience kit (B03, baseline §7): timeout, retry, circuit breaker, bulkhead, rate limiter
and idempotency, as a library with no I/O of its own. B04's LLM gateway is the first user."""

from kshitij.resilience.breaker import BreakerPolicy, CircuitBreaker, State
from kshitij.resilience.bulkhead import Bulkhead
from kshitij.resilience.clock import SYSTEM_CLOCK, Clock
from kshitij.resilience.errors import (
    BulkheadFull,
    CircuitOpen,
    IdempotencyConflict,
    RateLimited,
    ResilienceError,
    TimedOut,
)
from kshitij.resilience.idempotency import (
    Idempotency,
    IdempotencyStore,
    MemoryIdempotencyStore,
    StoredResult,
    fingerprint,
)
from kshitij.resilience.ratelimit import RateLimiter
from kshitij.resilience.retry import RetryPolicy, retry
from kshitij.resilience.timeout import with_timeout

__all__ = [
    "SYSTEM_CLOCK",
    "BreakerPolicy",
    "Bulkhead",
    "BulkheadFull",
    "CircuitBreaker",
    "CircuitOpen",
    "Clock",
    "Idempotency",
    "IdempotencyConflict",
    "IdempotencyStore",
    "MemoryIdempotencyStore",
    "RateLimited",
    "RateLimiter",
    "ResilienceError",
    "RetryPolicy",
    "State",
    "StoredResult",
    "TimedOut",
    "fingerprint",
    "retry",
    "with_timeout",
]
