"""Live smoke (baseline §15.3): real Vertex AI on the paid path, through the full gateway into a
real Postgres ledger. Spends money, so it runs only on demand: `uv run pytest -m live`.

Needs Application Default Credentials (gcloud auth application-default login
--impersonate-service-account=...) and KSHITIJ_GCP_PROJECT. A $0.50 run cap is the backstop.
"""

import os
from collections.abc import AsyncIterator
from decimal import Decimal

import psycopg
import pytest
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel

from kshitij.db import migrate
from kshitij.llm.gateway import Call, Gateway
from kshitij.llm.ledger import Ledger, Pool
from kshitij.llm.routing import Tier, load_routing
from kshitij.llm.vertex import VertexProvider

pytestmark = pytest.mark.live
RUN_CAP = Decimal("0.50")


class Sum(BaseModel):
    answer: int


@pytest.fixture
async def pool(database_url: str) -> AsyncIterator[Pool]:
    migrate.main(["upgrade", "head"])
    async with AsyncConnectionPool(database_url, min_size=1, max_size=2, open=False) as p:
        yield p


@pytest.mark.parametrize("tier", ["reason", "fill", "author"])
async def test_each_tier_answers_live_and_is_costed(
    pool: Pool, database_url: str, tier: Tier
) -> None:
    project = os.environ["KSHITIJ_GCP_PROJECT"]
    gateway = Gateway(
        VertexProvider(project),
        Ledger(pool),
        load_routing(),
        "live-smoke",
        RUN_CAP,
        ("global", None),
    )

    result = await gateway.generate(
        Call(
            "smoke",
            "v1",
            tier,
            {"a": "2", "b": "3"},
            schema=Sum,
            run_id=f"live-{tier}",
            run_cap_usd=RUN_CAP,
        )
    )

    assert result.data == {"answer": 5}
    assert Decimal(0) < result.cost_usd < RUN_CAP
    with psycopg.connect(database_url) as conn:
        row = conn.execute(
            "SELECT model, location, status, finish_reason, input_tokens, output_tokens, "
            "thinking_tokens, latency_ms, cost_usd FROM llm_calls WHERE call_id = %s",
            (result.call_id,),
        ).fetchone()
    assert row is not None
    print(
        f"\nLIVE {tier}: model={row[0]} location={row[1]} status={row[2]} finish={row[3]} "
        f"tokens in/out/thinking={row[4]}/{row[5]}/{row[6]} latency_ms={row[7]} cost_usd={row[8]}"
    )
