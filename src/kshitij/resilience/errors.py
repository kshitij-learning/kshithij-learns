"""Typed failures, each naming what refused and, where known, when to try again."""


class ResilienceError(Exception):
    """Base class: a protective control refused or cut off a call."""


class TimedOut(ResilienceError):
    def __init__(self, dependency: str, seconds: float) -> None:
        super().__init__(f"{dependency} did not answer within {seconds:g}s")
        self.dependency = dependency
        self.seconds = seconds


class CircuitOpen(ResilienceError):
    def __init__(self, name: str, retry_after: float) -> None:
        super().__init__(f"circuit {name} is open; retry in {retry_after:.1f}s")
        self.name = name
        self.retry_after = retry_after


class BulkheadFull(ResilienceError):
    def __init__(self, name: str) -> None:
        super().__init__(f"bulkhead {name} is full")
        self.name = name


class RateLimited(ResilienceError):
    def __init__(self, name: str, retry_after: float) -> None:
        super().__init__(f"rate limit {name} exceeded; retry in {retry_after:.1f}s")
        self.name = name
        self.retry_after = retry_after


class IdempotencyConflict(ResilienceError):
    def __init__(self, key: str) -> None:
        super().__init__(f"idempotency key {key!r} was already used for a different request")
        self.key = key
