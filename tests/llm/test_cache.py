"""Explicit context caches through the gateway (B04b): create, use, extend, delete, and what
each costs."""

import datetime
from decimal import Decimal

import pytest
from pydantic import BaseModel

from kshitij.llm.fake import json_response, tokens_of
from kshitij.llm.gateway import MIN_CACHE_TOKENS, Call
from kshitij.llm.prompts import load_prompt
from kshitij.llm.types import (
    BudgetExceeded,
    CacheTooSmall,
    CacheUnavailable,
    CachingUnsupported,
)
from tests.llm.conftest import GatewayFactory, MemoryLedger

D = Decimal


class Code(BaseModel):
    code: int


def table(lines: int) -> str:
    return "\n".join(f"item-{n:04d}: {(n * 7919) % 10000:04d}" for n in range(lines))


BIG = {"table": table(1500)}  # about 6,000 tokens by the fake's count


def lookup(cache: object, item: str = "item-0007") -> Call:
    return Call("cache_lookup", "v1", "fill", {"item": item}, schema=Code, cache=cache)  # type: ignore[arg-type]


async def test_a_cache_is_created_and_its_write_and_storage_are_costed(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    gateway, provider = make_gateway()

    cache = await gateway.create_cache("cache_smoke", "v1", "fill", BIG, ttl_seconds=1800)

    text = load_prompt("cache_smoke", "v1").render(BIG)
    tokens = tokens_of(text)
    assert tokens >= MIN_CACHE_TOKENS
    assert (cache.model, cache.location, cache.tokens) == (
        "gemini-3.5-flash-lite",
        "us-central1",
        tokens,
    )
    assert cache.provider_name in provider.caches
    (_, record, _) = ledger.rows[-1]
    # write at the input rate ($0.33 regional) + half an hour of storage at $1/MTok-hour
    expected = (tokens * D("0.33") + tokens * D("1.00") / 2) / 1_000_000
    assert record.response is not None
    assert (record.status, record.response.input_tokens) == ("cache_create", tokens)
    assert record.cost == expected.quantize(D("0.00000001"))
    assert ledger.caches[cache.cache_id][2] is False


async def test_a_call_that_uses_the_cache_is_billed_at_the_cached_rate(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    gateway, provider = make_gateway(json_response({"code": 5533}, input_tokens=40))
    cache = await gateway.create_cache("cache_smoke", "v1", "fill", BIG)

    result = await gateway.generate(lookup(cache))

    request = provider.requests[-1]
    assert request.cached_content == cache.provider_name
    assert result.data == {"code": 5533}
    (_, record, _) = ledger.rows[-1]
    assert record.response is not None
    assert (record.response.input_tokens, record.response.cached_tokens) == (
        40 + cache.tokens,
        cache.tokens,
    )
    # 40 fresh tokens at $0.33, the cached ones at $0.033, 20 out at $2.75
    expected = (40 * D("0.33") + cache.tokens * D("0.033") + 20 * D("2.75")) / 1_000_000
    assert result.cost_usd == expected.quantize(D("0.00000001"))


async def test_the_result_cache_tells_apart_calls_with_and_without_a_context(
    make_gateway: GatewayFactory,
) -> None:
    gateway, provider = make_gateway(json_response({"code": 1}))
    cache = await gateway.create_cache("cache_smoke", "v1", "fill", BIG)

    await gateway.generate(lookup(None))
    with_context = await gateway.generate(lookup(cache))
    again = await gateway.generate(lookup(cache))

    assert not with_context.cached
    assert again.cached
    assert len(provider.requests) == 2


async def test_argon_has_no_explicit_cache(make_gateway: GatewayFactory) -> None:
    gateway, _ = make_gateway(fallback=None)
    gateway.primary = "global"

    with pytest.raises(CachingUnsupported, match="gemini-4-argon"):
        await gateway.create_cache("cache_smoke", "v1", "author", BIG)


async def test_a_cache_below_the_minimum_is_refused_before_it_is_made(
    make_gateway: GatewayFactory,
) -> None:
    gateway, provider = make_gateway()

    with pytest.raises(CacheTooSmall) as raised:
        await gateway.create_cache("cache_smoke", "v1", "fill", {"table": table(10)})

    assert raised.value.minimum == MIN_CACHE_TOKENS
    assert provider.caches == {}


@pytest.mark.parametrize("ttl", [0, 59])
async def test_a_cache_must_live_a_minute(make_gateway: GatewayFactory, ttl: int) -> None:
    gateway, _ = make_gateway()

    with pytest.raises(CacheUnavailable, match="60 seconds"):
        await gateway.create_cache("cache_smoke", "v1", "fill", BIG, ttl_seconds=ttl)


async def test_a_cache_whose_cost_would_cross_the_cap_is_refused(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    gateway, provider = make_gateway(daily_cap="0.001")

    with pytest.raises(BudgetExceeded):
        await gateway.create_cache("cache_smoke", "v1", "fill", BIG, ttl_seconds=86_400)

    assert provider.caches == {}
    assert ledger.statuses() == [("budget_stop", "us-central1")]


async def test_an_expired_or_foreign_cache_is_refused(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    gateway, _provider = make_gateway()
    cache = await gateway.create_cache("cache_smoke", "v1", "fill", BIG, ttl_seconds=120)

    with pytest.raises(CacheUnavailable, match=r"not gemini-3\.8-flash"):
        await gateway.generate(Call("cache_lookup", "v1", "reason", {"item": "x"}, cache=cache))
    ledger.now += datetime.timedelta(minutes=3)
    with pytest.raises(CacheUnavailable, match="expired"):
        await gateway.generate(lookup(cache))
    with pytest.raises(CacheUnavailable, match="expired"):
        await gateway.extend_cache(cache, 600)


async def test_extending_charges_only_the_added_storage(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    gateway, _provider = make_gateway()
    cache = await gateway.create_cache("cache_smoke", "v1", "fill", BIG, ttl_seconds=600)

    ledger.now += datetime.timedelta(minutes=5)  # 5 minutes left; extend to 60 from now
    extended = await gateway.extend_cache(cache, 3600)

    assert extended.expires_at - cache.expires_at == datetime.timedelta(minutes=55)
    (_, record, _) = ledger.rows[-1]
    assert record.status == "cache_extend"
    assert record.cost == (cache.tokens * D("1.00") * 55 / 60 / 1_000_000).quantize(D("0.00000001"))
    assert ledger.caches[cache.cache_id][0].expires_at == extended.expires_at
    with pytest.raises(CacheUnavailable, match="60 seconds"):
        await gateway.extend_cache(extended, 30)


async def test_deleting_removes_the_cache_and_marks_it(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    gateway, provider = make_gateway()
    cache = await gateway.create_cache("cache_smoke", "v1", "fill", BIG)

    await gateway.delete_cache(cache)

    assert provider.caches == {}
    assert ledger.caches[cache.cache_id][2] is True
