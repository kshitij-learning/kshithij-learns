"""Live smoke (baseline §15.3): real Vertex AI on the paid path, through the full gateway into a
real Postgres ledger. Spends money, so it runs only on demand: `uv run pytest -m live`.

B04b adds a two-item batch round trip and an explicit-cache hit (under $0.05 together);
B05 adds four embeddings and a concept search (under $0.001); B06 checks the cost API
against a real smoke call and embedding.

Needs Application Default Credentials (gcloud auth application-default login
--impersonate-service-account=...) and KSHITIJ_GCP_PROJECT. A $0.50 run cap is the backstop.
"""

import asyncio
import os
import time
from collections.abc import AsyncIterator
from decimal import Decimal

import psycopg
import pytest
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel

from kshitij.db import migrate
from kshitij.explain.costs import Costs
from kshitij.explain.window import Window
from kshitij.llm.batch import Batches, BatchItem
from kshitij.llm.embeddings import Embedder, EmbedText
from kshitij.llm.gateway import Call, Gateway
from kshitij.llm.ledger import Ledger, Pool
from kshitij.llm.routing import Tier, load_embedding_route, load_routing
from kshitij.llm.vectors import VectorStore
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


# --- B04b: a batch round trip and a context-cache hit ---------------------------------------
# The batch bucket defaults to the dev one; a job can sit queued for a while, so the wait is
# configurable (LIVE_BATCH_WAIT_SECONDS, default 30 minutes).

BUCKET = os.environ.get("LIVE_BATCH_BUCKET", "kshitij-dev-llm-batch")


class Code(BaseModel):
    code: int


def live_gateway(pool: Pool, bucket: str | None = None) -> Gateway:
    return Gateway(
        VertexProvider(os.environ["KSHITIJ_GCP_PROJECT"], bucket),
        Ledger(pool),
        load_routing(),
        "live-smoke",
        RUN_CAP,
        ("global", None),
    )


async def test_a_batch_round_trip_is_costed_at_batch_rates(pool: Pool, database_url: str) -> None:
    gateway = live_gateway(pool, BUCKET)
    batches = Batches(gateway, pool)
    items = [BatchItem(f"q{a}", {"a": str(a), "b": "3"}) for a in (2, 4)]
    view = await batches.submit(
        "smoke", "v1", "fill", items, Sum.model_json_schema(), run_id="live-batch"
    )

    deadline = time.monotonic() + int(os.environ.get("LIVE_BATCH_WAIT_SECONDS", "1800"))
    while not view.collected and time.monotonic() < deadline:
        await asyncio.sleep(30)
        view = await batches.refresh(view.batch_id)
        print(f"\nBATCH {view.batch_id}: {view.state}")

    assert view.collected, f"batch still {view.state} at the deadline"
    assert [(i.key, i.status, i.data) for i in view.items] == [
        ("q2", "ok", {"answer": 5}),
        ("q4", "ok", {"answer": 7}),
    ]
    assert Decimal(0) < view.cost_usd < RUN_CAP
    with psycopg.connect(database_url) as conn:
        modes = conn.execute(
            "SELECT DISTINCT c.mode, p.mode FROM llm_calls c JOIN model_prices p USING (price_id) "
            "WHERE c.batch_id = %s",
            (view.batch_id,),
        ).fetchall()
    assert modes == [("batch", "batch")]
    print(f"\nLIVE batch: state={view.state} items={view.counts} cost_usd={view.cost_usd}")


async def test_a_context_cache_hit_is_billed_at_the_cached_rate(
    pool: Pool, database_url: str
) -> None:
    gateway = live_gateway(pool)
    table = "\n".join(f"item-{n:04d}: {(n * 7919) % 10000:04d}" for n in range(1500))
    cache = await gateway.create_cache("cache_smoke", "v1", "fill", {"table": table}, 600)
    try:
        result = await gateway.generate(
            Call("cache_lookup", "v1", "fill", {"item": "item-0007"}, schema=Code, cache=cache)
        )
    finally:
        await gateway.delete_cache(cache)

    assert result.data == {"code": (7 * 7919) % 10000}
    with psycopg.connect(database_url) as conn:
        row = conn.execute(
            "SELECT input_tokens, cached_tokens, cost_usd FROM llm_calls WHERE call_id = %s",
            (result.call_id,),
        ).fetchone()
        created = conn.execute(
            "SELECT cost_usd FROM llm_calls WHERE status = 'cache_create'"
        ).fetchone()
    assert row is not None
    assert created is not None
    assert row[1] >= cache.tokens > 4096
    print(
        f"\nLIVE cache: tokens={cache.tokens} create_cost_usd={created[0]} "
        f"hit input/cached={row[0]}/{row[1]} hit_cost_usd={row[2]}"
    )


# --- B05: embeddings and a real vector search --------------------------------------------------


async def test_embeddings_are_768_unit_vectors_and_search_finds_the_right_concept(
    pool: Pool, database_url: str
) -> None:
    with psycopg.connect(database_url, autocommit=True) as conn:
        for concept_id, subject, name in [
            ("MAT.DOMAIN", "Mathematics", "Domain of a function"),
            ("PHY.NLM", "Physics", "Newton's second law of motion"),
            ("CHE.EQ", "Chemistry", "Chemical equilibrium and Le Chatelier's principle"),
        ]:
            conn.execute(
                "INSERT INTO concept_nodes (concept_id, subject, level, name) "
                "VALUES (%s, %s, 5, %s)",
                (concept_id, subject, name),
            )
    embedder = Embedder(live_gateway(pool), load_embedding_route())
    store = VectorStore(embedder, pool)

    filled = await store.backfill("concepts")
    hits, query = await store.search_concepts(
        "For which values of x is f(x) = 1/(x - 2) defined?", k=3
    )

    assert filled.embedded == 3
    assert len(query.values) == 768
    assert abs(sum(v * v for v in query.values) - 1) < 1e-9
    assert hits[0].concept_id == "MAT.DOMAIN"
    print(
        f"\nLIVE embed: backfill cost_usd={filled.cost_usd} query cost_usd={query.cost_usd} "
        f"top={[(h.concept_id, round(h.similarity, 3)) for h in hits]}"
    )


# --- B06: the cost of real smoke calls, explained by the API ---------------------------------


async def test_the_cost_api_explains_real_smoke_calls(pool: Pool, database_url: str) -> None:
    gateway = live_gateway(pool)
    call = Call(
        "smoke",
        "v1",
        "fill",
        {"a": "2", "b": "3"},
        schema=Sum,
        entity_type="smoke",
        entity_id="b06",
    )
    first = await gateway.generate(call)
    again = await gateway.generate(call)  # answered from the result cache
    embedded = await Embedder(gateway, load_embedding_route()).embed(
        EmbedText("domain of a function", "RETRIEVAL_QUERY", entity_type="smoke", entity_id="b06")
    )

    costs = Costs(pool)
    summary = await costs.summary(Window.of(None, None))
    _, totals, _ = await costs.entity("smoke", "b06")
    by_model, _ = await costs.by("model", Window.of(None, None))

    with psycopg.connect(database_url) as conn:
        ((calls, cost),) = conn.execute("SELECT count(*), sum(cost_usd) FROM llm_calls").fetchall()
    assert (summary.calls, summary.cost_usd) == (calls, cost) == (totals.calls, totals.cost_usd)
    assert summary.cost_usd == first.cost_usd + embedded.cost_usd
    assert (again.cached, summary.cache_hits, summary.saved_usd) == (True, 1, first.cost_usd)
    assert {g.key for g in by_model} == {"gemini-3.5-flash-lite", "gemini-embedding-001"}
    print(
        f"\nLIVE cost API: calls={summary.calls} cost_usd={summary.cost_usd} "
        f"by_model={[(g.key, str(g.totals.cost_usd)) for g in by_model]} "
        f"saved_usd={summary.saved_usd}"
    )
