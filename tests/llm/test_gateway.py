"""The gateway on the fake provider: routing, cost across a price change, budget stop, breaker
fallback, finish-reason handling and the result cache (the B04a unit-test list)."""

import asyncio
import dataclasses
import datetime
import logging
from decimal import Decimal

import pytest
from opentelemetry.sdk.trace import TracerProvider
from pydantic import BaseModel

from kshitij.llm.fake import json_response
from kshitij.llm.gateway import Call
from kshitij.llm.types import (
    BudgetExceeded,
    ModelBlocked,
    OutputTruncated,
    PriceMissing,
    PromptError,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    SchemaInvalid,
)
from kshitij.resilience import BreakerPolicy, CircuitOpen, TimedOut
from tests.llm.conftest import GatewayFactory, MemoryLedger


class Sum(BaseModel):
    answer: int


def smoke(tier: str = "reason", **kwargs: object) -> Call:
    return Call("smoke", "v1", tier, {"a": "2", "b": "3"}, schema=Sum, **kwargs)  # type: ignore[arg-type]


def unavailable() -> ProviderError:
    return ProviderError(503, True, "vertex 503")


# --- routing and the happy path --------------------------------------------------------------


async def test_a_call_returns_validated_data_and_writes_one_costed_row(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    gateway, provider = make_gateway(
        json_response({"answer": 5}, input_tokens=1000, output_tokens=200)
    )

    result = await gateway.generate(smoke(run_id="run-1", entity_type="paper", entity_id="P1"))

    assert result.data == {"answer": 5}
    assert (result.model, result.location, result.cached, result.attempts) == (
        "gemini-3.8-flash",
        "us-central1",
        False,
        1,
    )
    # regional 3.8 Flash in Nov 2026: 1000 x $0.825 + 200 x $4.125 per million
    assert result.cost_usd == Decimal("0.00165000")
    ((_, row, _),) = ledger.rows
    assert (row.status, row.run_id, row.entity_id, row.attempt) == ("ok", "run-1", "P1", 1)
    request = provider.requests[0]
    assert "Add 2 and 3" in request.prompt
    assert request.response_schema == Sum.model_json_schema()


@pytest.mark.parametrize(
    ("tier", "model", "thinking", "max_tokens"),
    [
        ("reason", "gemini-3.8-flash", None, 8192),
        ("fill", "gemini-3.5-flash-lite", "low", 4096),
        ("chat", "gemini-3.5-flash-lite", "low", 1024),
    ],
)
async def test_tiers_route_to_their_models(
    make_gateway: GatewayFactory, tier: str, model: str, thinking: str | None, max_tokens: int
) -> None:
    gateway, provider = make_gateway()

    await gateway.generate(smoke(tier))

    request = provider.requests[0]
    assert (request.model, request.thinking_level, request.max_output_tokens) == (
        model,
        thinking,
        max_tokens,
    )


async def test_an_unpriced_model_is_refused_before_calling(
    make_gateway: GatewayFactory,
) -> None:
    gateway, provider = make_gateway()

    with pytest.raises(PriceMissing, match="gemini-4-argon"):
        await gateway.generate(smoke("author"))
    assert provider.requests == []


async def test_the_trace_id_is_recorded(make_gateway: GatewayFactory, ledger: MemoryLedger) -> None:
    gateway, _ = make_gateway()

    with TracerProvider().get_tracer("t").start_as_current_span("request") as span:
        await gateway.generate(smoke())

    assert ledger.rows[0][1].trace_id == format(span.get_span_context().trace_id, "032x")


# --- cost across a price change --------------------------------------------------------------


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (datetime.datetime(2026, 12, 31, 23, 59, tzinfo=datetime.UTC), Decimal("0.00165000")),
        (datetime.datetime(2027, 1, 1, 0, 0, tzinfo=datetime.UTC), Decimal("0.00330000")),
    ],
)
async def test_cost_follows_the_price_in_force_on_the_day(
    make_gateway: GatewayFactory, ledger: MemoryLedger, day: datetime.datetime, expected: Decimal
) -> None:
    ledger.now = day
    gateway, _ = make_gateway(json_response({"answer": 5}, input_tokens=1000, output_tokens=200))

    assert (await gateway.generate(smoke())).cost_usd == expected


# --- budget guard ----------------------------------------------------------------------------


async def test_the_daily_cap_stops_the_call_before_it_is_made(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    gateway, provider = make_gateway(
        json_response({"answer": 5}, input_tokens=1_000_000), daily_cap="0.5"
    )
    await gateway.generate(Call("smoke", "v1", "reason", {"a": "1", "b": "1"}, schema=Sum))

    with pytest.raises(BudgetExceeded, match=r"api-studio daily budget of \$0\.5") as raised:
        await gateway.generate(smoke())

    # 1,000,000 input x $0.825 + 20 output x $4.125, per million
    assert raised.value.spent == Decimal("0.82508250")
    assert len(provider.requests) == 1
    assert ledger.statuses()[-1] == ("budget_stop", "us-central1")


def events(caplog: pytest.LogCaptureFixture, name: str) -> list[dict[str, object]]:
    found = [r.event for r in caplog.records if hasattr(r, "event")]
    return [e for e in found if e["name"] == name]


async def test_each_budget_level_is_told_once_a_day(
    make_gateway: GatewayFactory, ledger: MemoryLedger, caplog: pytest.LogCaptureFixture
) -> None:
    # Each call costs $0.825; the cap makes that 41%, 82% and then 123% of the day's budget.
    gateway, _ = make_gateway(json_response({"answer": 5}, input_tokens=1_000_000), daily_cap="2")

    async def ask(n: int) -> None:
        await gateway.generate(Call("smoke", "v1", "reason", {"a": str(n), "b": "1"}, schema=Sum))

    with caplog.at_level(logging.INFO, "kshitij.events"):
        for n in range(3):
            await ask(n)
        for _ in range(2):
            with pytest.raises(BudgetExceeded):
                await ask(9)
        assert [e["percent"] for e in events(caplog, "budget")] == [80, 100]
        ledger.now += datetime.timedelta(days=1)
        for n in range(10, 13):
            await ask(n)
    assert [e["percent"] for e in events(caplog, "budget")] == [80, 100, 80]
    assert events(caplog, "budget")[0]["cap_usd"] == 2.0


async def test_the_run_cap_stops_only_that_run(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    gateway, provider = make_gateway(json_response({"answer": 5}, input_tokens=1_000_000))
    run = {"run_id": "run-7", "run_cap_usd": Decimal("0.5")}
    await gateway.generate(Call("smoke", "v1", "reason", {"a": "1", "b": "1"}, schema=Sum, **run))  # type: ignore[arg-type]

    with pytest.raises(BudgetExceeded, match="run run-7"):
        await gateway.generate(smoke(run_id="run-7", run_cap_usd=Decimal("0.5")))
    await gateway.generate(smoke(run_id="run-8"))  # another run is unaffected

    assert len(provider.requests) == 2


async def test_yesterdays_spend_does_not_count_today(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    gateway, _ = make_gateway(json_response({"answer": 5}, input_tokens=1_000_000), daily_cap="0.5")
    await gateway.generate(Call("smoke", "v1", "reason", {"a": "1", "b": "1"}, schema=Sum))

    ledger.now += datetime.timedelta(days=1)

    assert (await gateway.generate(smoke())).data == {"answer": 5}


# --- retry, breaker and fallback -------------------------------------------------------------


async def test_a_retryable_error_is_retried_and_every_attempt_is_a_row(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    gateway, _ = make_gateway(unavailable(), json_response({"answer": 5}))

    result = await gateway.generate(smoke())

    assert result.attempts == 2
    assert ledger.statuses() == [("error", "us-central1"), ("ok", "us-central1")]
    assert ledger.rows[0][1].cost == 0  # Vertex charges only for 200 responses


async def test_a_client_error_is_not_retried(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    gateway, provider = make_gateway(ProviderError(400, False, "vertex 400: bad schema"))

    with pytest.raises(ProviderError, match="400"):
        await gateway.generate(smoke())
    assert len(provider.requests) == 1


async def test_timeouts_are_retried_then_raised(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    async def never(request: ProviderRequest) -> ProviderResponse:
        await asyncio.Event().wait()
        raise AssertionError

    gateway, provider = make_gateway(timeout=0.01)
    provider.generate = never  # type: ignore[method-assign]

    with pytest.raises(TimedOut):
        await gateway.generate(smoke())
    assert ledger.statuses() == [("timeout", "us-central1")] * 3


async def test_repeated_timeouts_open_the_breaker(
    make_gateway: GatewayFactory, ledger: MemoryLedger, caplog: pytest.LogCaptureFixture
) -> None:
    """Timeouts count as failures: after enough in a row the model is refused at once
    (moved here from the transcription test, where it raced with sibling chunks; v0.49)."""

    async def never(request: ProviderRequest) -> ProviderResponse:
        await asyncio.Event().wait()
        raise AssertionError

    gateway, provider = make_gateway(timeout=0.01, fallback=None)
    provider.generate = never  # type: ignore[method-assign]

    for _ in range(2):  # 3 tries each: the 5th timeout in a row opens the breaker
        with pytest.raises((TimedOut, CircuitOpen)):
            await gateway.generate(smoke())
    with pytest.raises(CircuitOpen):
        await gateway.generate(smoke())
    assert [e["state"] for e in events(caplog, "breaker")] == ["open"]


async def test_a_call_may_wait_longer_than_the_default(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    """v0.35: a build step whose calls run long (graph edges) sets its own limit; every other
    call keeps the gateway's."""

    async def slow(request: ProviderRequest) -> ProviderResponse:
        await asyncio.sleep(0.05)
        return json_response({"answer": 5})

    gateway, provider = make_gateway(timeout=0.01)
    provider.generate = slow  # type: ignore[method-assign]

    result = await gateway.generate(smoke(timeout_seconds=1.0))
    with pytest.raises(TimedOut):
        await gateway.generate(Call("smoke", "v1", "reason", {"a": "1", "b": "1"}, schema=Sum))
    assert result.data == {"answer": 5}


async def test_an_open_breaker_falls_back_to_the_global_endpoint(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    def regional_down(request: ProviderRequest) -> ProviderResponse:
        if request.location == "us-central1":
            raise unavailable()
        return json_response({"answer": 5}, input_tokens=1000, output_tokens=200)

    gateway, _ = make_gateway(script=regional_down, breaker=BreakerPolicy(consecutive_failures=1))

    result = await gateway.generate(smoke())

    assert (result.location, result.data) == ("global", {"answer": 5})
    assert result.cost_usd == Decimal("0.00150000")  # priced at the global rate
    assert ledger.statuses() == [
        ("error", "us-central1"),
        ("circuit_open", "us-central1"),
        ("ok", "global"),
    ]


async def test_without_a_fallback_an_open_breaker_is_raised(
    make_gateway: GatewayFactory,
) -> None:
    gateway, _ = make_gateway(
        unavailable(), fallback=None, breaker=BreakerPolicy(consecutive_failures=1)
    )

    with pytest.raises(CircuitOpen, match=r"gemini-3\.8-flash@us-central1"):
        await gateway.generate(smoke())


# --- finish reasons and output validation ----------------------------------------------------


def finished(reason: str, text: str = "") -> ProviderResponse:
    return ProviderResponse(text, reason, 100, 0, 10, 0)


@pytest.mark.parametrize("reason", ["SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKED"])
async def test_blocked_output_is_raised_and_never_retried(
    make_gateway: GatewayFactory, ledger: MemoryLedger, reason: str
) -> None:
    gateway, provider = make_gateway(finished(reason))

    with pytest.raises(ModelBlocked, match=reason):
        await gateway.generate(smoke())
    assert len(provider.requests) == 1
    assert ledger.statuses() == [("blocked", "us-central1")]


async def test_truncated_output_is_reported(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    gateway, _ = make_gateway(finished("MAX_TOKENS", '{"answ'))

    with pytest.raises(OutputTruncated, match="8192"):
        await gateway.generate(smoke())
    assert ledger.statuses() == [("truncated", "us-central1")]


@pytest.mark.parametrize("text", ["not json", '{"answer": "five"}', '{"total": 5}'])
async def test_output_that_breaks_the_schema_is_marked_and_raised(
    make_gateway: GatewayFactory, ledger: MemoryLedger, text: str
) -> None:
    gateway, _ = make_gateway(finished("STOP", text))

    with pytest.raises(SchemaInvalid) as raised:
        await gateway.generate(smoke())
    assert raised.value.text == text
    assert ledger.statuses() == [("schema_invalid", "us-central1")]


async def test_a_json_schema_dict_returns_parsed_json(make_gateway: GatewayFactory) -> None:
    gateway, provider = make_gateway(json_response({"answer": 5}))
    schema = {"type": "object", "properties": {"answer": {"type": "integer"}}}

    result = await gateway.generate(
        Call("smoke", "v1", "fill", {"a": "2", "b": "3"}, schema=schema)
    )

    assert result.data == {"answer": 5}
    assert provider.requests[0].response_schema == schema


async def test_without_a_schema_only_text_is_returned(make_gateway: GatewayFactory) -> None:
    gateway, provider = make_gateway(finished("STOP", "five"))

    result = await gateway.generate(Call("smoke", "v1", "chat", {"a": "2", "b": "3"}))

    assert (result.text, result.data) == ("five", None)
    assert provider.requests[0].response_schema is None


# --- result cache and prompt registry --------------------------------------------------------


async def test_a_repeat_call_is_served_from_the_cache_at_no_cost(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    gateway, provider = make_gateway(json_response({"answer": 5}))

    first = await gateway.generate(smoke())
    again = await gateway.generate(smoke())

    assert (again.cached, again.data, again.cost_usd, again.attempts) == (
        True,
        first.data,
        Decimal(0),
        0,
    )
    assert len(provider.requests) == 1
    assert ledger.statuses() == [("ok", "us-central1"), ("cache_hit", "us-central1")]


async def test_a_fresh_call_skips_the_cache(make_gateway: GatewayFactory) -> None:
    """v0.42: a re-run after a rejection calls the model again."""
    gateway, provider = make_gateway(json_response({"answer": 5}))

    await gateway.generate(smoke())
    fresh = await gateway.generate(dataclasses.replace(smoke(), fresh=True))
    after = await gateway.generate(smoke())

    assert not fresh.cached
    assert len(provider.requests) == 2
    assert after.cached  # the first stored answer still serves a plain call


async def test_different_inputs_or_tiers_are_not_cache_hits(make_gateway: GatewayFactory) -> None:
    gateway, provider = make_gateway(json_response({"answer": 5}))

    await gateway.generate(smoke())
    await gateway.generate(Call("smoke", "v1", "reason", {"a": "2", "b": "4"}, schema=Sum))
    await gateway.generate(smoke("fill"))

    assert len(provider.requests) == 3


async def test_failures_are_not_cached(make_gateway: GatewayFactory) -> None:
    gateway, provider = make_gateway(finished("STOP", "not json"), json_response({"answer": 5}))

    with pytest.raises(SchemaInvalid):
        await gateway.generate(smoke())
    assert (await gateway.generate(smoke())).data == {"answer": 5}
    assert len(provider.requests) == 2


async def test_a_changed_prompt_under_an_old_version_is_refused(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    ledger.prompts[("smoke", "v1")] = "0" * 64
    gateway, provider = make_gateway()

    with pytest.raises(PromptError, match="changed after registration"):
        await gateway.generate(smoke())
    assert provider.requests == []


def test_the_model_is_not_sent_keywords_vertex_rejects() -> None:
    """Vertex answers a response schema holding maxItems with a bare 400 (B10, live); the
    keyword is dropped from what is sent, but field names that happen to match are kept."""
    import json

    from pydantic import Field

    from kshitij.llm.gateway import json_schema

    class Item(BaseModel):
        maxItems: int  # a field called like the keyword

    class Many(BaseModel):
        items: list[Item] = Field(min_length=1, max_length=3)

    sent = json_schema(Many)
    assert sent is not None
    assert "maxItems" not in json.dumps(sent["properties"])
    assert sent["properties"]["items"]["minItems"] == 1
    assert sent["$defs"]["Item"]["properties"]["maxItems"] == {
        "title": "Maxitems",
        "type": "integer",
    }
    assert json_schema({"type": "array", "maxItems": 2}) == {"type": "array"}
    assert json_schema(None) is None


# --- B12: documents and a per-call thinking level ---------------------------------------------


async def test_documents_go_to_the_provider_and_into_the_cache_key(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    from kshitij.llm.types import Document

    reply = json_response({"answer": 5})
    gateway, provider = make_gateway(reply, reply, reply)
    page_a = Document("application/pdf", b"%PDF page a")
    page_b = Document("application/pdf", b"%PDF page b")

    await gateway.generate(smoke(documents=(page_a,), thinking_level="low"))
    again = await gateway.generate(smoke(documents=(page_a,), thinking_level="low"))
    other = await gateway.generate(smoke(documents=(page_b,), thinking_level="low"))
    plain = await gateway.generate(smoke())

    assert again.cached  # the same document and settings: the stored result
    assert not other.cached
    assert not plain.cached
    sent = provider.requests
    assert [r.documents for r in sent] == [(page_a,), (page_b,), ()]
    assert [r.thinking_level for r in sent] == ["low", "low", None]  # reason's default is None


async def test_a_document_key_keeps_the_cache_key_when_the_bytes_change(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    """Poppler writes a fresh /ID into every cut: the same pages, other bytes. A stable key
    names the document for the cache instead (B12, found live)."""
    from kshitij.llm.types import Document

    reply = json_response({"answer": 5})
    gateway, provider = make_gateway(reply, reply)
    first = Document("application/pdf", b"%PDF pages 19-30 /ID 1", "paper-sha:19-30")
    recut = Document("application/pdf", b"%PDF pages 19-30 /ID 2", "paper-sha:19-30")
    other = Document("application/pdf", b"%PDF pages 19-30 /ID 3", "paper-sha:19-25")

    await gateway.generate(smoke(documents=(first,)))
    assert (await gateway.generate(smoke(documents=(recut,)))).cached
    assert not (await gateway.generate(smoke(documents=(other,)))).cached
    assert len(provider.requests) == 2


def test_a_batch_line_refuses_documents() -> None:
    from kshitij.llm.types import Document, ProviderRequest
    from kshitij.llm.vertex import batch_line, generate_contents

    request = ProviderRequest("m", "global", "read it", None, None, 10)
    assert generate_contents(request) == "read it"
    with_pdf = ProviderRequest(
        "m", "global", "read it", None, None, 10, documents=(Document("application/pdf", b"x"),)
    )
    (content,) = generate_contents(with_pdf)
    assert [p.inline_data.mime_type if p.inline_data else p.text for p in content.parts] == [
        "application/pdf",
        "read it",
    ]
    with pytest.raises(ValueError, match="text only"):
        batch_line("label", with_pdf)
