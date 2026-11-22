"""B03 demo: each resilience tool on the real clock, against a simulated flaky dependency."""

import asyncio
import contextlib

from kshitij.resilience import (
    BreakerPolicy,
    Bulkhead,
    BulkheadFull,
    CircuitBreaker,
    CircuitOpen,
    Idempotency,
    IdempotencyConflict,
    MemoryIdempotencyStore,
    RateLimited,
    RateLimiter,
    RetryPolicy,
    State,
    TimedOut,
    fingerprint,
    retry,
    with_timeout,
)


class Unavailable(Exception):
    """Stands in for a 503 from Gemini."""


async def main() -> None:
    try:
        await with_timeout("gemini", 0.05, lambda: asyncio.sleep(1))
    except TimedOut as exc:
        print("timeout:", exc)

    attempts = 0

    async def flaky() -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise Unavailable("503")
        return "answer"

    policy = RetryPolicy(attempts=3, base_delay=0.05, max_delay=0.2)
    result = await retry(flaky, policy, lambda e: isinstance(e, Unavailable))
    print(f"retry: {result!r} after {attempts} attempts")

    def log(name: str, old: State, new: State) -> None:
        print(f"breaker {name}: {old} -> {new}")

    breaker = CircuitBreaker("gemini", BreakerPolicy(open_seconds=0.2), on_transition=log)

    async def down() -> None:
        raise Unavailable("503")

    for _ in range(5):
        with contextlib.suppress(Unavailable):
            await breaker.call(down)
    try:
        await breaker.call(down)
    except CircuitOpen as exc:
        print("refused without calling:", exc)
    await asyncio.sleep(0.25)
    print("probe:", await breaker.call(lambda: asyncio.sleep(0, "recovered")))

    bulkhead = Bulkhead("reason-tier", max_concurrent=1)
    held = asyncio.create_task(bulkhead.call(lambda: asyncio.sleep(0.05)))
    await asyncio.sleep(0)
    try:
        await bulkhead.call(lambda: asyncio.sleep(0))
    except BulkheadFull as exc:
        print("bulkhead:", exc)
    await held

    limiter = RateLimiter("tutor-per-student", rate=1.0, burst=2)
    limiter.acquire("student-1")
    limiter.acquire("student-1")
    try:
        limiter.acquire("student-1")
    except RateLimited as exc:
        print("rate limit:", exc)

    runs = 0

    async def submit() -> dict[str, str]:
        nonlocal runs
        runs += 1
        return {"card": "misconception M-17"}

    once = Idempotency(MemoryIdempotencyStore())
    body = fingerprint({"question": "Q1", "option": "B"})
    first = await once.run("answer-42", body, submit)
    replay = await once.run("answer-42", body, submit)
    print(f"idempotency: {first} then {replay}, ran {runs} time(s)")
    try:
        await once.run("answer-42", fingerprint({"question": "Q1", "option": "C"}), submit)
    except IdempotencyConflict as exc:
        print("idempotency:", exc)


asyncio.run(main())
