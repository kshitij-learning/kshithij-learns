"""Token-bucket rate limiter per key, for example per user (baseline §8).

Counts are per process: with N instances a key gets up to N times the rate. That is the
MVP trade-off (brief decision 4); exact daily caps are budget counters in the database (B04).
"""

from dataclasses import dataclass

from kshitij.resilience.clock import SYSTEM_CLOCK, Clock
from kshitij.resilience.errors import RateLimited


@dataclass
class _Bucket:
    tokens: float
    updated: float


class RateLimiter:
    def __init__(
        self,
        name: str,
        rate: float,
        burst: int,
        clock: Clock = SYSTEM_CLOCK,
        max_keys: int = 100_000,
    ) -> None:
        if rate <= 0 or burst < 1 or max_keys < 1:
            raise ValueError("rate > 0, burst >= 1 and max_keys >= 1 are required")
        self.name = name
        self.rate = rate  # tokens per second
        self.burst = burst
        self.clock = clock
        self.max_keys = max_keys
        self._buckets: dict[str, _Bucket] = {}

    def acquire(self, key: str) -> None:
        """Take one token for `key`, or raise RateLimited with the wait until one is free."""
        now = self.clock.now()
        bucket = self._buckets.get(key)
        if bucket is None:
            if len(self._buckets) >= self.max_keys:
                self._forget_idle(now)
            bucket = self._buckets[key] = _Bucket(float(self.burst), now)
        bucket.tokens = min(self.burst, bucket.tokens + (now - bucket.updated) * self.rate)
        bucket.updated = now
        if bucket.tokens < 1:
            raise RateLimited(self.name, (1 - bucket.tokens) / self.rate)
        bucket.tokens -= 1

    def _forget_idle(self, now: float) -> None:
        """Drop keys whose bucket has refilled: forgetting them changes no decision."""
        full_after = self.burst / self.rate
        idle = [k for k, b in self._buckets.items() if now - b.updated >= full_after]
        for key in idle:
            del self._buckets[key]
