"""Circuit breaker per dependency (baseline §7.1).

Closed: calls pass. Opens after `consecutive_failures` failures in a row, or when at least
`failure_rate` of the last `window` calls failed (only once the window is full). Open: calls
are refused for `open_seconds`. Half-open: exactly one trial call passes; success closes the
circuit, failure opens it again. Results of calls that started under an earlier state are
ignored, so a slow call cannot reopen or close a circuit it no longer speaks for.
"""

from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum

from kshitij.resilience.clock import SYSTEM_CLOCK, Clock
from kshitij.resilience.errors import CircuitOpen


class State(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


@dataclass(frozen=True)
class BreakerPolicy:
    consecutive_failures: int = 5
    window: int = 20
    failure_rate: float = 0.5
    open_seconds: float = 30.0


Transition = Callable[[str, State, State], None]


class CircuitBreaker:
    def __init__(
        self,
        name: str,
        policy: BreakerPolicy | None = None,
        clock: Clock = SYSTEM_CLOCK,
        is_failure: Callable[[Exception], bool] = lambda _: True,
        on_transition: Transition | None = None,
    ) -> None:
        self.name = name
        self.policy = policy or BreakerPolicy()
        self.clock = clock
        self.is_failure = is_failure
        self.on_transition = on_transition
        self.state = State.CLOSED
        self._recent: deque[bool] = deque(maxlen=self.policy.window)  # True = failure
        self._consecutive = 0
        self._opened_at = 0.0
        self._generation = 0  # bumped on every transition; stale results are ignored
        self._probing = False

    async def call[T](self, call: Callable[[], Awaitable[T]]) -> T:
        generation, probe = self._admit()
        try:
            result = await call()
        except Exception as exc:
            self._record(generation, probe, failed=self.is_failure(exc))
            raise
        finally:
            if probe:
                self._probing = False
        self._record(generation, probe, failed=False)
        return result

    def _admit(self) -> tuple[int, bool]:
        if self.state is State.OPEN:
            remaining = self._opened_at + self.policy.open_seconds - self.clock.now()
            if remaining > 0:
                raise CircuitOpen(self.name, remaining)
            self._move(State.HALF_OPEN)
        if self.state is State.HALF_OPEN:
            if self._probing:
                raise CircuitOpen(self.name, 0.0)
            self._probing = True
            return self._generation, True
        return self._generation, False

    def _record(self, generation: int, probe: bool, failed: bool) -> None:
        if generation != self._generation:
            return
        if probe:
            self._move(State.OPEN if failed else State.CLOSED)
            return
        self._recent.append(failed)
        if not failed:
            self._consecutive = 0
            return  # a success never trips the circuit
        self._consecutive += 1
        window_full = len(self._recent) == self.policy.window
        rate = sum(self._recent) / len(self._recent)
        if self._consecutive >= self.policy.consecutive_failures or (
            window_full and rate >= self.policy.failure_rate
        ):
            self._move(State.OPEN)

    def _move(self, new: State) -> None:
        old, self.state = self.state, new
        self._generation += 1
        if new is State.OPEN:
            self._opened_at = self.clock.now()
        if new is State.CLOSED:
            self._recent.clear()
            self._consecutive = 0
        if self.on_transition is not None:
            self.on_transition(self.name, old, new)
