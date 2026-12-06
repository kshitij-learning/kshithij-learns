"""The embedding service (B05): size and normalisation (M3), task types, cost, the result
cache, retries, the budget, and all-or-nothing batches."""

import asyncio
import math
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from kshitij.llm.embeddings import Embedder, EmbedText, as_pgvector, normalise
from kshitij.llm.fake import FakeProvider, fake_vector
from kshitij.llm.routing import EmbeddingRoute, load_embedding_route
from kshitij.llm.types import (
    BudgetExceeded,
    EmbeddingInvalid,
    EmbedRequest,
    EmbedResponse,
    ProviderError,
)
from kshitij.resilience import RetryPolicy, TimedOut
from tests.llm.conftest import GatewayFactory, MemoryLedger

D = Decimal
ROUTE = EmbeddingRoute(
    model="gemini-embedding-001", location="asia-south1", dimensions=768, max_concurrent=4
)


def embedder(make_gateway: GatewayFactory, daily_cap: str = "25") -> tuple[Embedder, FakeProvider]:
    gateway, provider = make_gateway(daily_cap=daily_cap)
    return Embedder(
        gateway, ROUTE, timeout_seconds=0.05, retry_policy=RetryPolicy(3, 0.0, 0.0)
    ), provider


def length(values: list[float]) -> float:
    return math.sqrt(math.fsum(v * v for v in values))


# --- normalisation (M3) ------------------------------------------------------------------------


def test_vectors_are_scaled_to_unit_length() -> None:
    unit = normalise([3.0, 4.0], 2)

    assert unit == [0.6, 0.8]
    assert as_pgvector(unit) == "[0.6,0.8]"


@pytest.mark.parametrize(
    ("values", "error"),
    [
        ([1.0], "expected 2 values, got 1"),
        ([0.0, 0.0], "no direction"),
        ([math.inf, 1.0], "no direction"),
    ],
)
def test_wrong_sized_or_directionless_vectors_are_refused(values: list[float], error: str) -> None:
    with pytest.raises(EmbeddingInvalid, match=error):
        normalise(values, 2)


def test_the_shipped_route_is_768_dimensions_of_gemini_embedding_001(tmp_path: Path) -> None:
    assert load_embedding_route() == EmbeddingRoute(
        model="gemini-embedding-001", location="asia-south1", dimensions=768, max_concurrent=16
    )
    bare = tmp_path / "routing.toml"
    bare.write_text('[tiers.reason]\nmodel = "m"\nmax_concurrent = 1\nmax_output_tokens = 1\n')
    with pytest.raises(ValueError, match=r"no \[embedding\]"):
        load_embedding_route(bare)


# --- one text --------------------------------------------------------------------------------


async def test_a_text_is_embedded_normalised_and_costed(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    service, provider = embedder(make_gateway)
    item = EmbedText("Domain of a function", "RETRIEVAL_DOCUMENT", title="Domain")

    done = await service.embed(item)

    assert provider.embeds == [
        EmbedRequest(
            "gemini-embedding-001", "asia-south1", item.text, "RETRIEVAL_DOCUMENT", 768, "Domain"
        )
    ]
    raw = fake_vector(item.text, "RETRIEVAL_DOCUMENT", 768)
    assert length(raw) > 1.5  # the fake is deliberately not unit length
    assert math.isclose(length(done.values), 1.0, rel_tol=1e-12)
    assert done.values == normalise(raw, 768)
    (_, row, _) = ledger.rows[-1]
    assert (row.task, row.prompt_version, row.tier, row.status) == ("embed", None, "embed", "ok")
    tokens = len(item.text) // 4
    assert done.cost_usd == row.cost == (tokens * D("0.15") / 1_000_000).quantize(D("0.00000001"))


async def test_a_repeat_is_free_and_identical_but_a_new_task_type_is_not(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    service, provider = embedder(make_gateway)
    first = await service.embed(EmbedText("x squared", "SEMANTIC_SIMILARITY"))

    again = await service.embed(EmbedText("x squared", "SEMANTIC_SIMILARITY"))
    query = await service.embed(EmbedText("x squared", "RETRIEVAL_QUERY"))

    assert (again.values, again.cached, again.cost_usd) == (first.values, True, D(0))
    assert not query.cached
    assert query.values != first.values
    assert len(provider.embeds) == 2
    assert [r.status for _, r, _ in ledger.rows] == ["ok", "cache_hit", "ok"]


@pytest.mark.parametrize(
    ("item", "error"),
    [
        (EmbedText("  ", "RETRIEVAL_QUERY"), "empty"),
        (EmbedText("x", "RETRIEVAL_QUERY", title="t"), "only valid with RETRIEVAL_DOCUMENT"),
    ],
)
async def test_bad_inputs_are_refused_before_any_call(
    make_gateway: GatewayFactory, item: EmbedText, error: str
) -> None:
    service, provider = embedder(make_gateway)

    with pytest.raises(EmbeddingInvalid, match=error):
        await service.embed(item)
    assert provider.embeds == []


async def test_throttling_is_retried_but_a_bad_request_is_not(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    service, provider = embedder(make_gateway)
    outcomes: list[Exception | None] = [ProviderError(429, True, "quota"), None]

    def script(request: EmbedRequest) -> EmbedResponse:
        outcome = outcomes.pop(0) if outcomes else ProviderError(400, False, "too long")
        if outcome is not None:
            raise outcome
        return EmbedResponse(fake_vector(request.text, request.task_type, 768), 5)

    provider.embed_script = script

    await service.embed(EmbedText("a", "RETRIEVAL_QUERY"))
    with pytest.raises(ProviderError, match="too long"):
        await service.embed(EmbedText("b", "RETRIEVAL_QUERY"))

    assert [r.status for _, r, _ in ledger.rows] == ["error", "ok", "error"]


async def test_a_slow_call_times_out_and_is_retried(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    service, provider = embedder(make_gateway)

    async def slow(request: EmbedRequest) -> EmbedResponse:
        await asyncio.sleep(1)
        raise AssertionError("not reached")

    provider.embed = slow  # type: ignore[method-assign]

    with pytest.raises(TimedOut):
        await service.embed(EmbedText("a", "RETRIEVAL_QUERY"))
    assert [r.status for _, r, _ in ledger.rows] == ["timeout"] * 3


async def test_a_wrong_sized_vector_is_billed_and_refused_without_retry(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    service, provider = embedder(make_gateway)
    provider.embed_script = lambda request: EmbedResponse([1.0] * 3072, 7)

    with pytest.raises(EmbeddingInvalid, match="expected 768 values, got 3072"):
        await service.embed(EmbedText("a", "RETRIEVAL_QUERY"))

    (_, row, _) = ledger.rows[-1]
    assert (row.status, len(ledger.rows), row.cost > 0) == ("error", 1, True)


async def test_the_budget_stops_embeddings_too(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    service, _provider = embedder(make_gateway, daily_cap="0.0000001")
    await service.embed(EmbedText("a long enough text to cost something", "RETRIEVAL_QUERY"))

    with pytest.raises(BudgetExceeded):
        await service.embed(EmbedText("another one", "RETRIEVAL_QUERY"))
    assert ledger.rows[-1][1].status == "budget_stop"


# --- many texts ------------------------------------------------------------------------------


async def test_many_texts_come_back_in_order(make_gateway: GatewayFactory) -> None:
    service, _ = embedder(make_gateway)
    items = [EmbedText(f"text {n}", "SEMANTIC_SIMILARITY") for n in range(20)]

    done = await service.embed_many(items)

    assert [d.values for d in done] == [
        normalise(fake_vector(i.text, i.task_type, 768), 768) for i in items
    ]


async def test_one_failure_fails_the_whole_set_with_its_own_error(
    make_gateway: GatewayFactory,
) -> None:
    service, provider = embedder(make_gateway)

    def script(request: EmbedRequest) -> EmbedResponse:
        if request.text == "bad":
            raise ProviderError(400, False, "refused")
        return EmbedResponse(fake_vector(request.text, request.task_type, 768), 3)

    provider.embed_script = script
    items = [EmbedText(t, "SEMANTIC_SIMILARITY") for t in ("a", "bad", "c")]

    with pytest.raises(ProviderError, match="refused"):
        await service.embed_many(items)


async def test_embed_many_waits_for_the_bulkhead_rather_than_overflowing_it(
    make_gateway: GatewayFactory,
) -> None:
    """More texts than `max_concurrent`, all in flight together, used to fail with
    BulkheadFull: the bulkhead has no queue (found in B14)."""
    service, provider = embedder(make_gateway)
    fast = provider.embed
    in_flight, peak = 0, 0

    async def slow(request: Any) -> Any:
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        await asyncio.sleep(0.005)
        in_flight -= 1
        return await fast(request)

    provider.embed = slow  # type: ignore[method-assign]
    done = await service.embed_many([EmbedText(f"t {n}", "SEMANTIC_SIMILARITY") for n in range(9)])

    assert len(done) == 9
    assert peak == ROUTE.max_concurrent
