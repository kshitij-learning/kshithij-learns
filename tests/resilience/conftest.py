import asyncio
import random

import pytest


class FakeClock:
    """Time moves only when a test or a sleep moves it."""

    def __init__(self) -> None:
        self.time = 1000.0
        self.sleeps: list[float] = []

    def now(self) -> float:
        return self.time

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.time += seconds
        await asyncio.sleep(0)

    def advance(self, seconds: float) -> None:
        self.time += seconds


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


class Boom(Exception):
    """A dependency failure."""


class Calls:
    """Counts calls and plays back a script of results: an Exception is raised, else returned."""

    def __init__(self, *script: object) -> None:
        self.script = list(script)
        self.count = 0

    async def __call__(self) -> object:
        self.count += 1
        outcome = self.script.pop(0) if self.script else "ok"
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class SeededRandom(random.Random):
    """Deterministic jitter for tests (seeded, never used for anything secret)."""
