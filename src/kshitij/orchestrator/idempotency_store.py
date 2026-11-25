"""The Postgres store behind resilience.Idempotency (B03 decision 3; B07).

First write wins across instances (INSERT ... ON CONFLICT DO NOTHING); expired keys read as
absent. Stored values must be JSON.
"""

import datetime
import json

from kshitij.llm.ledger import Pool
from kshitij.resilience.idempotency import StoredResult

DEFAULT_TTL = datetime.timedelta(hours=24)


class PostgresIdempotencyStore:
    def __init__(self, pool: Pool, ttl: datetime.timedelta = DEFAULT_TTL) -> None:
        self.pool = pool
        self.ttl = ttl

    async def get(self, key: str) -> StoredResult | None:
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute(
                    "SELECT fingerprint, value FROM idempotency_keys "
                    "WHERE key = %s AND expires_at > now()",
                    (key,),
                )
            ).fetchone()
        return StoredResult(row[0], row[1]) if row else None

    async def put(self, key: str, result: StoredResult) -> None:
        async with self.pool.connection() as conn:
            await conn.execute(
                "DELETE FROM idempotency_keys WHERE key = %s AND expires_at <= now()", (key,)
            )
            await conn.execute(
                "INSERT INTO idempotency_keys (key, fingerprint, value, expires_at) "
                "VALUES (%s, %s, %s, now() + %s) ON CONFLICT (key) DO NOTHING",
                (key, result.fingerprint, json.dumps(result.value, default=str), self.ttl),
            )
