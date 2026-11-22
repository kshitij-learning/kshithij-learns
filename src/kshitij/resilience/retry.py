"""Retry with exponential backoff and full jitter (baseline §7.1).

Only errors the caller's classifier marks as retryable are retried (429, 5xx, timeouts); a
safety or recitation block, or a bad request, fails at once (§7.1: "never retried blindly").
"""

import random
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from kshitij.resilience.clock import SYSTEM_CLOCK, Clock


@dataclass(frozen=True)
class RetryPolicy:
    attempts: int = 3  # first try plus two retries (§7.1)
    base_delay: float = 0.5
    max_delay: float = 8.0
    deadline: float | None = None  # seconds for all attempts together, waits included

    def __post_init__(self) -> None:
        if self.attempts < 1 or self.base_delay < 0 or self.max_delay < self.base_delay:
            raise ValueError("attempts >= 1 and 0 <= base_delay <= max_delay are required")

    def delay(self, retry_number: int, rng: random.Random) -> float:
        """Full jitter: uniform over [0, min(max_delay, base_delay * 2**(n-1))]."""
        ceiling = min(self.max_delay, self.base_delay * 2 ** (retry_number - 1))
        return rng.uniform(0, ceiling)


async def retry[T](
    call: Callable[[], Awaitable[T]],
    policy: RetryPolicy,
    retryable: Callable[[Exception], bool],
    clock: Clock = SYSTEM_CLOCK,
    rng: random.Random | None = None,
) -> T:
    """Run `call` until it succeeds, a non-retryable error occurs, the attempts run out, or
    the next wait would cross the deadline; the last error is raised unchanged."""
    rng = rng or random.SystemRandom()
    started = clock.now()
    attempt = 1
    while True:
        try:
            return await call()
        except Exception as exc:
            if attempt >= policy.attempts or not retryable(exc):
                raise
            wait = policy.delay(attempt, rng)
            if policy.deadline is not None and clock.now() - started + wait > policy.deadline:
                raise
        await clock.sleep(wait)
        attempt += 1
