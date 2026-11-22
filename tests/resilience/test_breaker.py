"""Every circuit-breaker state transition (B03 exit: unit tests must cover each one)."""

import asyncio

import pytest

from kshitij.resilience import BreakerPolicy, CircuitBreaker, CircuitOpen, State
from tests.resilience.conftest import Boom, Calls, FakeClock


class Recorder:
    def __init__(self) -> None:
        self.transitions: list[tuple[str, State, State]] = []

    def __call__(self, name: str, old: State, new: State) -> None:
        self.transitions.append((name, old, new))


@pytest.fixture
def recorder() -> Recorder:
    return Recorder()


@pytest.fixture
def breaker(clock: FakeClock, recorder: Recorder) -> CircuitBreaker:
    return CircuitBreaker(
        "gemini",
        clock=clock,
        is_failure=lambda exc: isinstance(exc, Boom),
        on_transition=recorder,
    )


def state(breaker: CircuitBreaker) -> State:
    """Read the state afresh: it changes behind awaits, which type narrowing cannot see."""
    return breaker.state


async def fail(breaker: CircuitBreaker, times: int) -> None:
    for _ in range(times):
        with pytest.raises(Boom):
            await breaker.call(Calls(Boom()))


async def open_it(breaker: CircuitBreaker) -> None:
    await fail(breaker, 5)
    assert state(breaker) is State.OPEN


async def test_closed_passes_results_through(breaker: CircuitBreaker) -> None:
    assert await breaker.call(Calls("value")) == "value"
    assert state(breaker) is State.CLOSED


async def test_closed_to_open_after_five_consecutive_failures(
    breaker: CircuitBreaker, recorder: Recorder
) -> None:
    await fail(breaker, 4)
    assert state(breaker) is State.CLOSED

    await fail(breaker, 1)

    assert state(breaker) is State.OPEN
    assert recorder.transitions == [("gemini", State.CLOSED, State.OPEN)]


async def test_a_success_resets_the_consecutive_count(breaker: CircuitBreaker) -> None:
    await fail(breaker, 4)
    await breaker.call(Calls("ok"))
    await fail(breaker, 4)

    assert state(breaker) is State.CLOSED


async def test_closed_to_open_at_half_failures_once_the_window_is_full(
    breaker: CircuitBreaker,
) -> None:
    for _ in range(9):
        await fail(breaker, 1)
        await breaker.call(Calls("ok"))
    assert state(breaker) is State.CLOSED  # 9 of 18: window not yet full

    await fail(breaker, 1)
    assert state(breaker) is State.CLOSED  # 10 of 19

    await breaker.call(
        Calls("ok")
    )  # window of 20 holds failures and successes 10/10... minus the first
    await fail(breaker, 1)

    assert state(breaker) is State.OPEN


async def test_errors_that_are_not_dependency_failures_do_not_count(
    breaker: CircuitBreaker,
) -> None:
    for _ in range(10):
        with pytest.raises(ValueError, match="bad request"):
            await breaker.call(Calls(ValueError("bad request")))

    assert state(breaker) is State.CLOSED


async def test_open_refuses_calls_without_making_them(
    breaker: CircuitBreaker, clock: FakeClock
) -> None:
    await open_it(breaker)
    clock.advance(10)
    calls = Calls("never")

    with pytest.raises(CircuitOpen) as raised:
        await breaker.call(calls)

    assert calls.count == 0
    assert raised.value.retry_after == pytest.approx(20)
    assert raised.value.name == "gemini"


async def test_open_to_half_open_to_closed_on_a_successful_probe(
    breaker: CircuitBreaker, clock: FakeClock, recorder: Recorder
) -> None:
    await open_it(breaker)
    clock.advance(30)

    assert await breaker.call(Calls("probe ok")) == "probe ok"

    assert state(breaker) is State.CLOSED
    assert [t[1:] for t in recorder.transitions] == [
        (State.CLOSED, State.OPEN),
        (State.OPEN, State.HALF_OPEN),
        (State.HALF_OPEN, State.CLOSED),
    ]
    await fail(breaker, 4)  # closing cleared the counts: four more failures do not reopen
    assert state(breaker) is State.CLOSED


async def test_half_open_to_open_on_a_failed_probe(
    breaker: CircuitBreaker, clock: FakeClock, recorder: Recorder
) -> None:
    await open_it(breaker)
    clock.advance(30)

    await fail(breaker, 1)

    assert state(breaker) is State.OPEN
    assert recorder.transitions[-1][1:] == (State.HALF_OPEN, State.OPEN)
    with pytest.raises(CircuitOpen) as raised:
        await breaker.call(Calls("never"))
    assert raised.value.retry_after == pytest.approx(30)  # the open period restarted


async def test_half_open_admits_exactly_one_probe(
    breaker: CircuitBreaker, clock: FakeClock
) -> None:
    await open_it(breaker)
    clock.advance(30)
    release = asyncio.Event()

    async def slow_probe() -> str:
        await release.wait()
        return "probe ok"

    probe = asyncio.create_task(breaker.call(slow_probe))
    await asyncio.sleep(0)
    with pytest.raises(CircuitOpen) as raised:
        await breaker.call(Calls("second"))
    assert raised.value.retry_after == 0

    release.set()
    assert await probe == "probe ok"
    assert state(breaker) is State.CLOSED


async def test_a_probe_that_gets_an_answer_closes_even_if_the_answer_is_an_error(
    breaker: CircuitBreaker, clock: FakeClock
) -> None:
    await open_it(breaker)
    clock.advance(30)

    with pytest.raises(ValueError, match="bad request"):
        await breaker.call(Calls(ValueError("bad request")))

    assert state(breaker) is State.CLOSED


async def test_a_cancelled_probe_frees_the_probe_slot(
    breaker: CircuitBreaker, clock: FakeClock
) -> None:
    await open_it(breaker)
    clock.advance(30)
    probe = asyncio.create_task(breaker.call(asyncio.Event().wait))
    await asyncio.sleep(0)

    probe.cancel()
    with pytest.raises(asyncio.CancelledError):
        await probe

    assert state(breaker) is State.HALF_OPEN
    assert await breaker.call(Calls("next probe")) == "next probe"
    assert state(breaker) is State.CLOSED


async def test_a_stale_result_cannot_change_a_newer_state(
    breaker: CircuitBreaker, clock: FakeClock
) -> None:
    release = asyncio.Event()

    async def slow_success() -> str:
        await release.wait()
        return "late"

    slow = asyncio.create_task(breaker.call(slow_success))
    await asyncio.sleep(0)
    await open_it(breaker)

    release.set()
    assert await slow == "late"
    assert state(breaker) is State.OPEN  # the late success started under CLOSED: ignored


async def test_defaults_follow_the_baseline_policy() -> None:
    breaker = CircuitBreaker("db")

    assert breaker.policy == BreakerPolicy(5, 20, 0.5, 30.0)
    await fail(breaker, 5)  # every exception counts by default; no hook is required
    assert state(breaker) is State.OPEN
