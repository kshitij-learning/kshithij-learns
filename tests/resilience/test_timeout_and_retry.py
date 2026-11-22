import asyncio
import random

import pytest

from kshitij.resilience import SYSTEM_CLOCK, RetryPolicy, TimedOut, retry, with_timeout
from tests.resilience.conftest import Boom, Calls, FakeClock, SeededRandom

# --- timeout ---------------------------------------------------------------------------------


async def test_a_fast_call_returns_its_value() -> None:
    assert await with_timeout("db", 1.0, Calls("value")) == "value"


async def test_a_slow_call_is_cancelled_and_named() -> None:
    cancelled = False

    async def hang() -> None:
        nonlocal cancelled
        try:
            await asyncio.Event().wait()
        finally:
            cancelled = True

    with pytest.raises(TimedOut, match=r"gemini did not answer within 0\.01s") as raised:
        await with_timeout("gemini", 0.01, hang)

    assert (raised.value.dependency, raised.value.seconds) == ("gemini", 0.01)
    assert isinstance(raised.value.__cause__, TimeoutError)
    assert cancelled


async def test_the_calls_own_timeout_error_is_not_relabelled() -> None:
    with pytest.raises(TimeoutError) as raised:
        await with_timeout("db", 5.0, Calls(TimeoutError("socket timeout")))

    assert not isinstance(raised.value, TimedOut)


# --- retry policy ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "arguments",
    [{"attempts": 0}, {"base_delay": -1.0}, {"base_delay": 2.0, "max_delay": 1.0}],
)
def test_invalid_policies_are_refused(arguments: dict[str, float]) -> None:
    with pytest.raises(ValueError, match="attempts"):
        RetryPolicy(**arguments)  # type: ignore[arg-type]


def test_delay_is_full_jitter_under_a_doubling_cap() -> None:
    policy = RetryPolicy(base_delay=0.5, max_delay=3.0)
    rng = SeededRandom(7)

    ceilings = [0.5, 1.0, 2.0, 3.0, 3.0]
    delays = [policy.delay(n, rng) for n in range(1, 6)]

    assert all(0 <= d <= c for d, c in zip(delays, ceilings, strict=True))
    assert len(set(delays)) == 5  # jittered, not fixed


# --- retry -----------------------------------------------------------------------------------


def retry_boom(exc: Exception) -> bool:
    return isinstance(exc, Boom)


async def test_success_needs_no_retry(clock: FakeClock) -> None:
    calls = Calls("done")

    assert await retry(calls, RetryPolicy(), retry_boom, clock, SeededRandom(1)) == "done"
    assert (calls.count, clock.sleeps) == (1, [])


async def test_retryable_errors_are_retried_with_jittered_waits(clock: FakeClock) -> None:
    calls = Calls(Boom(), Boom(), "done")
    policy = RetryPolicy(attempts=3)

    assert await retry(calls, policy, retry_boom, clock, SeededRandom(1)) == "done"

    expected = SeededRandom(1)
    assert calls.count == 3
    assert clock.sleeps == [policy.delay(1, expected), policy.delay(2, expected)]


async def test_non_retryable_errors_fail_at_once(clock: FakeClock) -> None:
    calls = Calls(ValueError("bad request"), "never reached")

    with pytest.raises(ValueError, match="bad request"):
        await retry(calls, RetryPolicy(), retry_boom, clock)
    assert (calls.count, clock.sleeps) == (1, [])


async def test_the_last_error_is_raised_when_attempts_run_out(clock: FakeClock) -> None:
    calls = Calls(Boom("1"), Boom("2"), Boom("3"), "never reached")

    with pytest.raises(Boom, match="3"):
        await retry(calls, RetryPolicy(attempts=3), retry_boom, clock)
    assert (calls.count, len(clock.sleeps)) == (3, 2)


async def test_no_wait_crosses_the_deadline(clock: FakeClock) -> None:
    calls = Calls(Boom("1"), Boom("2"), "never reached")
    # Every wait is 1s (base = max), and two of them would cross a 1.5s deadline.
    policy = RetryPolicy(attempts=5, base_delay=1.0, max_delay=1.0, deadline=1.5)

    class Ceiling(random.Random):
        def uniform(self, a: float, b: float) -> float:
            return b

    with pytest.raises(Boom, match="2"):
        await retry(calls, policy, retry_boom, clock, Ceiling())
    assert (calls.count, clock.sleeps) == (2, [1.0])


async def test_defaults_use_the_system_clock_and_randomness() -> None:
    calls = Calls(Boom(), "done")
    policy = RetryPolicy(base_delay=0.0, max_delay=0.0)

    assert await retry(calls, policy, retry_boom) == "done"
    assert SYSTEM_CLOCK.now() > 0
