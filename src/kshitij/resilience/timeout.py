"""Per-dependency timeouts (baseline §7.1)."""

import asyncio
from collections.abc import Awaitable, Callable

from kshitij.resilience.errors import TimedOut


async def with_timeout[T](dependency: str, seconds: float, call: Callable[[], Awaitable[T]]) -> T:
    """Run `call`, cancelling it and raising TimedOut if it takes longer than `seconds`.

    A TimeoutError raised by the call itself, before the deadline, propagates unchanged.
    """
    scope = asyncio.timeout(seconds)
    try:
        async with scope:
            return await call()
    except TimeoutError as exc:
        if scope.expired():
            raise TimedOut(dependency, seconds) from exc
        raise
