"""B08 demo: queue three dummy drafts, as B18's build loop will, through ReviewQueue.submit."""

import asyncio
import os

from psycopg_pool import AsyncConnectionPool

from kshitij.review.model import DUMMY_KINDS, Draft
from kshitij.review.queue import ReviewQueue

DRAFTS = {
    "K1": {"text": "Domain: the set of inputs for which f(x) is defined."},
    "K2": {"text": "Range: the set of all inputs of f."},  # wrong, to be edited
    "K3": {"text": "Inverse: any function has one."},  # wrong, to be rejected
}


async def main() -> None:
    async with AsyncConnectionPool(os.environ["DATABASE_URL"], min_size=1, max_size=1) as pool:
        queue = ReviewQueue(pool, dict(DUMMY_KINDS))
        for concept_id, payload in DRAFTS.items():
            item_id = await queue.submit(
                Draft(
                    kind="dummy",
                    subject="Mathematics",
                    entity_type="concept",
                    entity_id=concept_id,
                    payload=payload,
                    submitted_by="system",
                    layer="dummy_b",
                    scope_type="node",
                    scope_id=concept_id,
                    concept_id=concept_id,
                    source_ref={"book": "NCERT Class 12 Maths", "chapter": 1},
                )
            )
            print(f"queued {concept_id}: {item_id}")


asyncio.run(main())
