"""Review stats (baseline §9.3 pipeline view; B08): the queue now, and reviewer throughput.

The queue part is a snapshot per kind, subject and layer: counts by state, the age of the
oldest and the median pending item, and approve, edit and reject rates over decided items.
Throughput is per reviewer over a window: actions, and actions per active hour (hours with at
least one action), which is the approvals-per-hour figure §15.8 asks to measure.
"""

from dataclasses import dataclass
from decimal import Decimal

from kshitij.explain.window import Window
from kshitij.llm.ledger import Pool


@dataclass(frozen=True)
class QueueGroup:
    kind: str
    subject: str
    layer: str | None
    pending: int
    approved: int
    edited: int
    rejected: int
    oldest_pending_seconds: int | None
    median_pending_seconds: int | None

    def rate(self, count: int) -> Decimal | None:
        decided = self.approved + self.edited + self.rejected
        return (Decimal(count) / decided).quantize(Decimal("0.001")) if decided else None


@dataclass(frozen=True)
class Reviewer:
    actor: str
    actions: int
    approved: int
    edited: int
    rejected: int
    active_hours: int

    @property
    def per_active_hour(self) -> Decimal:
        return (Decimal(self.actions) / self.active_hours).quantize(Decimal("0.1"))


async def review_stats(
    pool: Pool, window: Window, subject: str | None = None
) -> tuple[list[QueueGroup], list[Reviewer]]:
    async with pool.connection() as conn:
        groups = await (
            await conn.execute(
                "SELECT kind, subject, layer, "
                "count(*) FILTER (WHERE state = 'pending'), "
                "count(*) FILTER (WHERE state = 'approved'), "
                "count(*) FILTER (WHERE state = 'edited'), "
                "count(*) FILTER (WHERE state = 'rejected'), "
                "floor(extract(epoch FROM now() - min(created_at) "
                "  FILTER (WHERE state = 'pending')))::int, "
                "floor(extract(epoch FROM percentile_cont(0.5) WITHIN GROUP "
                "  (ORDER BY now() - created_at) FILTER (WHERE state = 'pending')))::int "
                "FROM review_items WHERE (%(s)s::text IS NULL OR subject = %(s)s) "
                "GROUP BY 1, 2, 3 ORDER BY 1, 2, 3 NULLS FIRST",
                {"s": subject},
            )
        ).fetchall()
        reviewers = await (
            await conn.execute(
                "SELECT a.actor, count(*), "
                "count(*) FILTER (WHERE a.action = 'approve'), "
                "count(*) FILTER (WHERE a.action = 'edit'), "
                "count(*) FILTER (WHERE a.action = 'reject'), "
                "count(DISTINCT date_trunc('hour', a.created_at)) "
                "FROM review_actions a JOIN review_items i USING (item_id) "
                "WHERE a.created_at >= %(start)s AND a.created_at < %(end)s "
                "AND (%(s)s::text IS NULL OR i.subject = %(s)s) "
                "GROUP BY 1 ORDER BY 2 DESC, 1",
                {"start": window.start, "end": window.end, "s": subject},
            )
        ).fetchall()
    return [QueueGroup(*g) for g in groups], [Reviewer(*r) for r in reviewers]
