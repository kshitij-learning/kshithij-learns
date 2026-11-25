"""The gateway's own decisions (B06 decision 2): every budget refusal, and routing only when
it departs from the plan."""

from decimal import Decimal

import pytest

from kshitij.llm.fake import json_response
from kshitij.llm.gateway import Call
from kshitij.llm.types import BudgetExceeded, ProviderError, ProviderRequest, ProviderResponse
from kshitij.resilience import BreakerPolicy, CircuitOpen
from tests.llm.conftest import GatewayFactory, MemoryLedger


def smoke(a: str = "2", **fields: object) -> Call:
    return Call("smoke", "v1", "reason", {"a": a, "b": "3"}, **fields)  # type: ignore[arg-type]


async def test_a_budget_refusal_is_a_decision(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    gateway, _ = make_gateway(json_response({}, input_tokens=1_000_000), daily_cap="0.5")
    await gateway.generate(smoke())

    with pytest.raises(BudgetExceeded):
        await gateway.generate(smoke("4", entity_type="concept", entity_id="MAT.FUNC", run_id="r1"))

    (decision,) = ledger.decisions
    assert (decision.kind, decision.outcome, decision.actor) == ("budget_stop", "refused", "system")
    assert (decision.entity_type, decision.entity_id) == ("concept", "MAT.FUNC")
    assert decision.alternatives == {
        "cap": "api-studio daily",
        "limit_usd": "0.5",
        "spent_usd": "0.82508250",
        "estimate_usd": "0",
    }
    assert decision.prompt_version == "v1"
    assert decision.call_id is not None


async def test_a_refusal_without_an_entity_points_at_its_ledger_row(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    gateway, _ = make_gateway(json_response({}, input_tokens=1_000_000), daily_cap="0.5")
    await gateway.generate(smoke())

    with pytest.raises(BudgetExceeded):
        await gateway.generate(smoke("4"))

    (decision,) = ledger.decisions
    assert (decision.entity_type, decision.entity_id) == ("llm_call", str(decision.call_id))


def unavailable() -> ProviderError:
    return ProviderError(503, True, "down")


async def test_a_fallback_is_a_routing_decision(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    def regional_down(request: ProviderRequest) -> ProviderResponse:
        if request.location == "us-central1":
            raise unavailable()
        return json_response({"answer": 5})

    gateway, _ = make_gateway(script=regional_down, breaker=BreakerPolicy(consecutive_failures=1))

    await gateway.generate(smoke(entity_type="question", entity_id="Q1"))

    (decision,) = ledger.decisions
    assert (decision.kind, decision.outcome) == ("model_route", "fallback to global")
    assert (decision.entity_type, decision.entity_id) == ("question", "Q1")
    assert decision.reason == "circuit gemini-3.8-flash@us-central1 is open"
    assert decision.alternatives is not None
    assert decision.alternatives["breaker"] == "open"


async def test_an_open_breaker_without_a_fallback_is_a_refusal_decision(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    gateway, _ = make_gateway(
        unavailable(), fallback=None, breaker=BreakerPolicy(consecutive_failures=1)
    )

    with pytest.raises(CircuitOpen):
        await gateway.generate(smoke())

    (decision,) = ledger.decisions
    assert (decision.kind, decision.outcome) == ("model_route", "refused")
    assert (decision.entity_type, decision.entity_id) == ("task", "smoke/v1")


async def test_ordinary_calls_write_no_decisions(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    gateway, _ = make_gateway()

    await gateway.generate(smoke())

    assert ledger.decisions == []
    assert Decimal(0) < ledger.rows[0][1].cost
