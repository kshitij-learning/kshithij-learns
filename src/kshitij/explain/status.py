"""What an operator looks at first (baseline §13, Ops Console; B44): read-only."""

from dataclasses import dataclass
from decimal import Decimal

from kshitij.llm.gateway import Gateway
from kshitij.llm.ledger import Pool


@dataclass(frozen=True)
class Status:
    breakers: list[tuple[str, str]]
    spent_today: Decimal
    by_service: list[tuple[str, Decimal]]
    runs: dict[str, int]
    review_pending: int
    review_oldest_seconds: int | None


async def read_status(pool: Pool, gateway: Gateway) -> Status:
    midnight = gateway.today().replace(hour=0, minute=0, second=0, microsecond=0)
    spent, _ = await gateway.ledger.spent(gateway.service, None, midnight)
    async with pool.connection() as conn:
        services = await (
            await conn.execute(
                "SELECT service, sum(cost_usd) FROM llm_calls WHERE created_at >= %s "
                "GROUP BY service ORDER BY 2 DESC, 1",
                (midnight,),
            )
        ).fetchall()
        runs = await (
            await conn.execute("SELECT state, count(*) FROM pipeline_runs GROUP BY state")
        ).fetchall()
        review = await (
            await conn.execute(
                "SELECT count(*), extract(epoch FROM now() - min(created_at))::int "
                "FROM review_items WHERE state = 'pending'"
            )
        ).fetchone()
    pending, oldest = review if review is not None else (0, None)
    return Status(
        breakers=[(name, str(b.state)) for name, b in sorted(gateway.breakers.items())],
        spent_today=spent,
        by_service=[(str(s), Decimal(v)) for s, v in services],
        runs={str(s): int(n) for s, n in runs},
        review_pending=int(pending),
        review_oldest_seconds=oldest,
    )
