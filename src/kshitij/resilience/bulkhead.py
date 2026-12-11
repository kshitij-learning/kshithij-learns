"""Bulkhead: a cap on concurrent calls plus a bounded queue (baseline §7.2).

When both are full the call is refused at once with BulkheadFull, so a slow dependency
sheds load instead of piling up waiting work.
"""

import asyncio
from collections.abc import Awaitable, Callable

from kshitij.resilience.errors import BulkheadFull


class Bulkhead:
    def __init__(self, name: str, max_concurrent: int, max_waiting: int = 0) -> None:
        if max_concurrent < 1 or max_waiting < 0:
            raise ValueError("max_concurrent >= 1 and max_waiting >= 0 are required")
        self.name = name
        self.max_waiting = max_waiting
        self._slots = asyncio.Semaphore(max_concurrent)
        self.active = 0
        self.waiting = 0

    async def call[T](self, call: Callable[[], Awaitable[T]], wait: bool = False) -> T:
        """Run `call` in a slot. With `wait`, queue for one however many wait (offline build
        work); without, refuse once `max_waiting` callers already queue (live traffic)."""
        if not wait and self._slots.locked() and self.waiting >= self.max_waiting:
            raise BulkheadFull(self.name)
        self.waiting += 1
        try:
            await self._slots.acquire()
        finally:
            self.waiting -= 1
        self.active += 1
        try:
            return await call()
        finally:
            self.active -= 1
            self._slots.release()
