"""Routing config, prompts, prices, the Vertex adapter's mapping, and the HTTP error model."""

from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx2
import pytest
from google.genai import errors, types
from pydantic import ValidationError

from kshitij.kernel.config import Settings
from kshitij.llm import api, vertex
from kshitij.llm.fake import FakeProvider, canned
from kshitij.llm.ledger import CallRecord, Price, endpoint_of
from kshitij.llm.prompts import load_prompt
from kshitij.llm.routing import load_routing
from kshitij.llm.types import (
    BatchInvalid,
    BatchNotFound,
    BudgetExceeded,
    CacheTooSmall,
    CacheUnavailable,
    CachingUnsupported,
    ModelBlocked,
    OutputTruncated,
    PriceMissing,
    PromptError,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    SchemaInvalid,
)
from kshitij.resilience import BulkheadFull, CircuitOpen, TimedOut

# --- routing ---------------------------------------------------------------------------------


def test_the_shipped_routing_matches_the_baseline() -> None:
    routes = load_routing()

    assert {tier: r.model for tier, r in routes.items()} == {
        "reason": "gemini-3.8-flash",
        "fill": "gemini-3.5-flash-lite",
        "author": "gemini-4-argon",
        "chat": "gemini-3.5-flash-lite",
    }
    assert routes["fill"].thinking_level == routes["chat"].thinking_level == "low"


@pytest.mark.parametrize(
    ("toml", "error"),
    [
        (
            '[tiers.reason]\nmodel = "m"\nmax_concurrent = 1\nmax_output_tokens = 1\n',
            "no route for",
        ),
        (
            '[tiers.reason]\nmodel = "m"\nmax_concurrent = 0\nmax_output_tokens = 1\n',
            "max_concurrent",
        ),
        (
            '[tiers.reason]\nmodel = "m"\nthinking_level = "max"\n'
            "max_concurrent = 1\nmax_output_tokens = 1\n",
            "thinking_level",
        ),
        ('[tiers.embed]\nmodel = "m"\nmax_concurrent = 1\nmax_output_tokens = 1\n', "tiers"),
    ],
)
def test_bad_routing_is_refused_at_startup(tmp_path: Path, toml: str, error: str) -> None:
    path = tmp_path / "routing.toml"
    path.write_text(toml)

    with pytest.raises((ValueError, ValidationError), match=error):
        load_routing(path)


# --- prompts ---------------------------------------------------------------------------------


def test_prompts_render_with_exactly_their_variables() -> None:
    prompt = load_prompt("smoke", "v1")

    assert "Add 2 and 3." in prompt.render({"a": "2", "b": "3"})
    assert len(prompt.sha256) == 64
    with pytest.raises(PromptError, match=r"missing \['b'\], unused \[\]"):
        prompt.render({"a": "2"})
    with pytest.raises(PromptError, match=r"unused \['c'\]"):
        prompt.render({"a": "2", "b": "3", "c": "4"})


@pytest.mark.parametrize(
    ("task", "version", "error"),
    [("../etc", "v1", "invalid"), ("smoke", "1", "invalid"), ("nothing", "v1", "no prompt")],
)
def test_unknown_or_unsafe_prompt_names_are_refused(task: str, version: str, error: str) -> None:
    with pytest.raises(PromptError, match=error):
        load_prompt(task, version)


# --- prices ----------------------------------------------------------------------------------


def test_cost_bills_cached_input_at_the_cache_rate_and_thinking_as_output() -> None:
    price = Price(1, Decimal("0.75"), Decimal("3.75"), Decimal("0.075"))
    response = ProviderResponse("", "STOP", 10_000, 4_000, 500, 1_500)

    # 6000 x 0.75 + 4000 x 0.075 + (500 + 1500) x 3.75, per million
    assert price.cost(response) == Decimal("0.01230000")


def test_a_record_without_a_response_costs_nothing() -> None:
    record = CallRecord("s", "t", "v1", "reason", "m", "global", 0, "budget_stop")

    assert record.cost == 0
    assert (endpoint_of("global"), endpoint_of("asia-south1")) == ("global", "regional")


# --- the fake provider -----------------------------------------------------------------------


async def test_the_canned_fake_answers_schema_and_text_calls() -> None:
    provider = FakeProvider()
    with_schema = ProviderRequest("m", "global", "x" * 40, {"type": "object"}, None, 10)
    plain = ProviderRequest("m", "global", "hello", None, None, 10)

    assert (await provider.generate(with_schema)).text == "{}"
    assert canned(plain).finish_reason == "STOP"
    assert provider.requests == [with_schema]


# --- the Vertex adapter ----------------------------------------------------------------------


def response(**fields: Any) -> types.GenerateContentResponse:
    return types.GenerateContentResponse.model_validate(fields)


def test_vertex_responses_map_to_tokens_text_and_finish_reason() -> None:
    mapped = vertex.to_response(
        response(
            candidates=[
                {
                    "content": {
                        "parts": [
                            {"text": "thinking...", "thought": True},
                            {"text": '{"answer": 5}'},
                        ]
                    },
                    "finish_reason": "STOP",
                }
            ],
            usage_metadata={
                "prompt_token_count": 40,
                "cached_content_token_count": 10,
                "candidates_token_count": 6,
                "thoughts_token_count": 30,
            },
        )
    )

    assert mapped == ProviderResponse('{"answer": 5}', "STOP", 40, 10, 6, 30)


def test_a_refused_prompt_maps_to_blocked() -> None:
    mapped = vertex.to_response(response(prompt_feedback={"block_reason": "SAFETY"}))

    assert (mapped.finish_reason, mapped.text, mapped.input_tokens) == ("BLOCKED", "", 0)


def test_a_response_without_a_reason_is_unspecified() -> None:
    assert vertex.to_response(response()).finish_reason == "FINISH_REASON_UNSPECIFIED"
    no_content = vertex.to_response(response(candidates=[{"finish_reason": "SAFETY"}]))
    assert (no_content.finish_reason, no_content.text) == ("SAFETY", "")


class FakeModels:
    def __init__(self, outcome: Any) -> None:
        self.outcome = outcome
        self.calls: list[dict[str, Any]] = []

    async def generate_content(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def patched(
    monkeypatch: pytest.MonkeyPatch, outcome: Any
) -> tuple[vertex.VertexProvider, FakeModels]:
    provider = vertex.VertexProvider("proj")
    models = FakeModels(outcome)
    client = SimpleNamespace(aio=SimpleNamespace(models=models))
    monkeypatch.setattr(provider, "_client", lambda location: client)
    return provider, models


REQUEST = ProviderRequest("gemini-3.8-flash", "us-central1", "p", {"type": "object"}, "low", 64)


async def test_vertex_requests_carry_schema_thinking_and_limits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider, models = patched(
        monkeypatch,
        response(candidates=[{"content": {"parts": [{"text": "{}"}]}, "finish_reason": "STOP"}]),
    )

    assert (await provider.generate(REQUEST)).text == "{}"

    config = models.calls[0]["config"]
    assert models.calls[0]["model"] == "gemini-3.8-flash"
    assert config.response_mime_type == "application/json"
    assert config.response_json_schema == {"type": "object"}
    assert config.thinking_config.thinking_level == types.ThinkingLevel.LOW
    assert config.max_output_tokens == 64


@pytest.mark.parametrize(
    ("error", "status", "retryable"),
    [
        (errors.ClientError(429, {"error": {"message": "quota"}}), 429, True),
        (errors.ClientError(400, {"error": {"message": "bad"}}), 400, False),
        (errors.ServerError(503, {"error": {"message": "down"}}), 503, True),
        (httpx2.ConnectError("refused"), None, True),
    ],
)
async def test_vertex_errors_are_classified(
    monkeypatch: pytest.MonkeyPatch, error: Exception, status: int | None, retryable: bool
) -> None:
    provider, _ = patched(monkeypatch, error)

    with pytest.raises(ProviderError) as raised:
        await provider.generate(REQUEST)
    assert (raised.value.status, raised.value.retryable) == (status, retryable)


def test_vertex_clients_are_made_once_per_location() -> None:
    provider = vertex.VertexProvider("proj")

    first = provider._client("us-central1")

    assert provider._client("us-central1") is first
    assert provider._client("global") is not first


# --- HTTP error model and settings -----------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (BudgetExceeded("run r", Decimal(1), Decimal(2)), 402, "budget_exceeded"),
        (PromptError("bad"), 422, "invalid_prompt"),
        (ModelBlocked("SAFETY"), 422, "model_blocked"),
        (OutputTruncated(10), 502, "output_truncated"),
        (SchemaInvalid("x", "y"), 502, "schema_invalid"),
        (CircuitOpen("m", 12.4), 503, "model_unavailable"),
        (BulkheadFull("reason"), 503, "model_busy"),
        (TimedOut("m", 60), 504, "model_timeout"),
        (ProviderError(500, True, "x"), 502, "model_error"),
        (PriceMissing("x"), 500, "unpriced_model"),
        (BatchInvalid("x"), 422, "invalid_batch"),
        (BatchNotFound("x"), 404, "not_found"),
        (CachingUnsupported("x"), 422, "caching_unsupported"),
        (CacheTooSmall(10, 4096), 422, "cache_too_small"),
        (CacheUnavailable("x"), 409, "cache_unavailable"),
    ],
)
def test_gateway_failures_have_stable_http_codes(error: Exception, status: int, code: str) -> None:
    mapped = api.to_api_error(error)

    assert (mapped.status, mapped.code) == (status, code)
    if isinstance(error, CircuitOpen):
        assert mapped.headers == {"Retry-After": "12"}


def test_unexpected_errors_are_not_disguised() -> None:
    with pytest.raises(RuntimeError, match="surprise"):
        api.to_api_error(RuntimeError("surprise"))


@pytest.mark.parametrize("environment", ["staging", "prod"])
def test_shared_environments_must_use_the_real_model(environment: str) -> None:
    with pytest.raises(ValidationError, match="real model provider"):
        Settings(environment=environment, gcp_project="p", database_url="postgresql://u@h/d")  # type: ignore[arg-type]
