"""Idempotent execution (baseline §7.4): a repeated request with the same key gets the stored
result instead of running again.

The same key with a different request fingerprint is refused. Concurrent duplicates in one
process share a single run. A failed run stores nothing, so the client may retry. Across
instances the store itself must serialise first writes; the Postgres store arrives with its
first caller (B07 or B30, brief decision 3).
"""

import asyncio
import hashlib
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol, cast

from kshitij.resilience.clock import SYSTEM_CLOCK, Clock
from kshitij.resilience.errors import IdempotencyConflict


@dataclass(frozen=True)
class StoredResult:
    fingerprint: str
    value: object


class IdempotencyStore(Protocol):
    async def get(self, key: str) -> StoredResult | None: ...

    async def put(self, key: str, result: StoredResult) -> None: ...


class MemoryIdempotencyStore:
    """Process-local store with expiry; for tests, local runs and single-instance use."""

    def __init__(self, ttl_seconds: float = 24 * 3600, clock: Clock = SYSTEM_CLOCK) -> None:
        self.ttl_seconds = ttl_seconds
        self.clock = clock
        self._entries: dict[str, tuple[float, StoredResult]] = {}

    async def get(self, key: str) -> StoredResult | None:
        entry = self._entries.get(key)
        if entry is None:
            return None
        stored_at, result = entry
        if self.clock.now() - stored_at >= self.ttl_seconds:
            del self._entries[key]
            return None
        return result

    async def put(self, key: str, result: StoredResult) -> None:
        self._entries[key] = (self.clock.now(), result)


def fingerprint(payload: Any) -> str:
    """SHA-256 of the canonical JSON form, so key order and spacing do not matter."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


class Idempotency:
    def __init__(self, store: IdempotencyStore) -> None:
        self.store = store
        self._running: dict[str, tuple[str, asyncio.Future[object]]] = {}

    async def run[T](self, key: str, request: str, call: Callable[[], Awaitable[T]]) -> T:
        """Run `call` once per `key`; `request` is the fingerprint of the request body."""
        stored = await self.store.get(key)
        if stored is not None:
            return cast(T, self._matching(key, request, stored.fingerprint, stored.value))
        if key in self._running:
            running_request, shared = self._running[key]
            self._matching(key, request, running_request, None)
            return cast(T, await asyncio.shield(shared))

        future: asyncio.Future[object] = asyncio.get_running_loop().create_future()
        self._running[key] = (request, future)
        try:
            value = await call()
            await self.store.put(key, StoredResult(request, value))
        except Exception as exc:
            future.set_exception(exc)
            future.exception()  # marks it retrieved when no duplicate is waiting
            raise
        except BaseException:  # cancelled: duplicates waiting on this run are cancelled too
            future.cancel()
            raise
        finally:
            del self._running[key]
        future.set_result(value)
        return value

    @staticmethod
    def _matching(key: str, request: str, original: str, value: object) -> object:
        if request != original:
            raise IdempotencyConflict(key)
        return value
