import asyncio
import uuid

import pytest

from kshitij.resilience import (
    Bulkhead,
    BulkheadFull,
    Idempotency,
    IdempotencyConflict,
    MemoryIdempotencyStore,
    RateLimited,
    RateLimiter,
    StoredResult,
    fingerprint,
)
from tests.resilience.conftest import Boom, Calls, FakeClock

# --- bulkhead --------------------------------------------------------------------------------


@pytest.mark.parametrize(("concurrent", "waiting"), [(0, 0), (1, -1)])
def test_bulkhead_limits_must_be_sane(concurrent: int, waiting: int) -> None:
    with pytest.raises(ValueError, match="max_concurrent"):
        Bulkhead("x", concurrent, waiting)


async def test_calls_under_the_cap_run(clock: FakeClock) -> None:
    bulkhead = Bulkhead("reason", max_concurrent=2)

    assert await bulkhead.call(Calls("a")) == "a"
    assert (bulkhead.active, bulkhead.waiting) == (0, 0)


async def hold(bulkhead: Bulkhead, release: asyncio.Event) -> "asyncio.Task[object]":
    async def held() -> str:
        await release.wait()
        return "held"

    task: asyncio.Task[object] = asyncio.create_task(bulkhead.call(held))
    await asyncio.sleep(0)
    return task


async def test_a_full_bulkhead_without_a_queue_refuses_at_once() -> None:
    bulkhead = Bulkhead("chat", max_concurrent=1)
    release = asyncio.Event()
    first = await hold(bulkhead, release)
    calls = Calls("never")

    with pytest.raises(BulkheadFull, match="bulkhead chat is full"):
        await bulkhead.call(calls)

    assert calls.count == 0
    release.set()
    assert await first == "held"


async def test_the_queue_admits_up_to_its_size_then_refuses() -> None:
    bulkhead = Bulkhead("fill", max_concurrent=1, max_waiting=1)
    release = asyncio.Event()
    first = await hold(bulkhead, release)
    queued = asyncio.create_task(bulkhead.call(Calls("queued")))
    await asyncio.sleep(0)
    assert (bulkhead.active, bulkhead.waiting) == (1, 1)

    with pytest.raises(BulkheadFull):
        await bulkhead.call(Calls("refused"))

    release.set()
    assert (await first, await queued) == ("held", "queued")
    assert (bulkhead.active, bulkhead.waiting) == (0, 0)


async def test_a_failing_call_frees_its_slot() -> None:
    bulkhead = Bulkhead("embed", max_concurrent=1)

    with pytest.raises(Boom):
        await bulkhead.call(Calls(Boom()))

    assert await bulkhead.call(Calls("next")) == "next"


async def test_a_cancelled_waiter_leaves_the_queue() -> None:
    bulkhead = Bulkhead("fill", max_concurrent=1, max_waiting=1)
    release = asyncio.Event()
    first = await hold(bulkhead, release)
    waiter = asyncio.create_task(bulkhead.call(Calls("never")))
    await asyncio.sleep(0)

    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter

    assert bulkhead.waiting == 0
    release.set()
    await first


# --- rate limiter ----------------------------------------------------------------------------


@pytest.mark.parametrize(("rate", "burst", "keys"), [(0, 1, 1), (1, 0, 1), (1, 1, 0)])
def test_rate_limits_must_be_sane(rate: float, burst: int, keys: int) -> None:
    with pytest.raises(ValueError, match="rate"):
        RateLimiter("x", rate, burst, max_keys=keys)


def test_a_burst_is_allowed_then_the_caller_is_told_when_to_return(clock: FakeClock) -> None:
    limiter = RateLimiter("tutor", rate=0.5, burst=3, clock=clock)
    for _ in range(3):
        limiter.acquire("student-1")

    with pytest.raises(RateLimited) as raised:
        limiter.acquire("student-1")

    assert raised.value.retry_after == pytest.approx(2.0)  # one token per 2 s
    assert raised.value.name == "tutor"


def test_tokens_refill_with_time_up_to_the_burst(clock: FakeClock) -> None:
    limiter = RateLimiter("api", rate=1.0, burst=2, clock=clock)
    limiter.acquire("u")
    limiter.acquire("u")

    clock.advance(1.0)
    limiter.acquire("u")
    clock.advance(100.0)  # a long idle refills to the burst, not beyond
    limiter.acquire("u")
    limiter.acquire("u")

    with pytest.raises(RateLimited):
        limiter.acquire("u")


def test_keys_are_limited_independently(clock: FakeClock) -> None:
    limiter = RateLimiter("api", rate=1.0, burst=1, clock=clock)
    limiter.acquire("a")

    limiter.acquire("b")
    with pytest.raises(RateLimited):
        limiter.acquire("a")


def test_idle_keys_are_forgotten_when_the_table_is_full(clock: FakeClock) -> None:
    limiter = RateLimiter("api", rate=1.0, burst=2, clock=clock, max_keys=2)
    limiter.acquire("a")
    limiter.acquire("b")

    limiter.acquire("c")  # a and b are not yet refilled: kept
    assert set(limiter._buckets) == {"a", "b", "c"}

    clock.advance(2.0)
    limiter.acquire("d")  # everything refilled: forgotten without changing any decision
    assert set(limiter._buckets) == {"d"}


# --- idempotency -----------------------------------------------------------------------------


def test_fingerprints_ignore_key_order_but_not_content() -> None:
    answer = uuid.UUID("12345678-1234-4234-8234-123456789012")

    assert fingerprint({"a": 1, "b": answer}) == fingerprint({"b": answer, "a": 1})
    assert fingerprint({"a": 1}) != fingerprint({"a": 2})


@pytest.fixture
def idempotency(clock: FakeClock) -> Idempotency:
    return Idempotency(MemoryIdempotencyStore(clock=clock))


async def test_a_replay_returns_the_stored_result_without_running(
    idempotency: Idempotency,
) -> None:
    calls = Calls({"card": 1}, {"card": 2})

    first = await idempotency.run("key-1", "req", calls)
    replay = await idempotency.run("key-1", "req", calls)

    assert first == replay == {"card": 1}
    assert calls.count == 1


async def test_the_same_key_for_a_different_request_is_refused(idempotency: Idempotency) -> None:
    await idempotency.run("key-1", "req-a", Calls("done"))

    with pytest.raises(IdempotencyConflict, match="key-1"):
        await idempotency.run("key-1", "req-b", Calls("never"))


async def test_concurrent_duplicates_share_one_run(idempotency: Idempotency) -> None:
    release = asyncio.Event()
    count = 0

    async def work() -> str:
        nonlocal count
        count += 1
        await release.wait()
        return "once"

    first = asyncio.create_task(idempotency.run("k", "req", work))
    await asyncio.sleep(0)
    second = asyncio.create_task(idempotency.run("k", "req", work))
    await asyncio.sleep(0)
    release.set()

    assert (await first, await second, count) == ("once", "once", 1)


async def test_a_concurrent_duplicate_with_a_different_request_is_refused(
    idempotency: Idempotency,
) -> None:
    release = asyncio.Event()

    async def work() -> str:
        await release.wait()
        return "done"

    first = asyncio.create_task(idempotency.run("k", "req-a", work))
    await asyncio.sleep(0)

    with pytest.raises(IdempotencyConflict):
        await idempotency.run("k", "req-b", work)
    release.set()
    assert await first == "done"


async def test_a_failure_is_not_stored_and_is_shared_with_waiters(
    idempotency: Idempotency,
) -> None:
    release = asyncio.Event()

    async def failing() -> str:
        await release.wait()
        raise Boom("dependency down")

    first = asyncio.create_task(idempotency.run("k", "req", failing))
    await asyncio.sleep(0)
    waiter = asyncio.create_task(idempotency.run("k", "req", failing))
    await asyncio.sleep(0)
    release.set()

    for task in (first, waiter):
        with pytest.raises(Boom, match="dependency down"):
            await task
    assert await idempotency.run("k", "req", Calls("retried")) == "retried"


async def test_a_cancelled_run_cancels_its_waiters_and_stores_nothing(
    idempotency: Idempotency,
) -> None:
    first = asyncio.create_task(idempotency.run("k", "req", asyncio.Event().wait))
    await asyncio.sleep(0)
    waiter = asyncio.create_task(idempotency.run("k", "req", Calls("never")))
    await asyncio.sleep(0)

    first.cancel()
    for task in (first, waiter):
        with pytest.raises(asyncio.CancelledError):
            await task
    assert await idempotency.run("k", "req", Calls("fresh")) == "fresh"


async def test_stored_results_expire(clock: FakeClock) -> None:
    store = MemoryIdempotencyStore(ttl_seconds=60, clock=clock)
    await store.put("k", StoredResult("req", "value"))

    clock.advance(59)
    assert await store.get("k") == StoredResult("req", "value")
    clock.advance(1)
    assert await store.get("k") is None
    assert await store.get("never-stored") is None
