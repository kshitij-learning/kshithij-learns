"""The build loop (B18) on the fake provider: the exit (one forced repair, one escalation),
termination, the repair prompt, escalation at most once, the human queue, and the ledger and
decision rows of every attempt."""

import asyncio
import uuid
from decimal import Decimal
from typing import Any

import pytest

from kshitij.build.contract import Contract, Target, Violation
from kshitij.build.dummy import DUMMY, DummyCard, summary_sentence
from kshitij.build.loop import BuildLoop
from kshitij.build.pipeline import step_handler, target_of
from kshitij.llm.fake import FakeProvider, canned, json_response
from kshitij.llm.types import BudgetExceeded, ProviderResponse
from kshitij.orchestrator.steps import StepContext, StepResult
from kshitij.review.model import Draft
from tests.llm.conftest import GatewayFactory, MemoryLedger

GOOD = {"title": "Domain", "summary": "Every condition on x must hold."}


class MemoryStager:
    def __init__(self) -> None:
        self.drafts: list[Draft] = []
        self.waiting: set[tuple[str, str, str]] = set()

    async def pending(self, kind: str, entity_type: str, entity_id: str) -> bool:
        return (kind, entity_type, entity_id) in self.waiting

    async def submit(self, draft: Draft) -> uuid.UUID:
        self.drafts.append(draft)
        self.waiting.add((draft.kind, draft.entity_type, draft.entity_id))
        return uuid.uuid4()


def make_loop(
    make_gateway: GatewayFactory, ledger: MemoryLedger, *outcomes: Any, script: Any = None
) -> tuple[BuildLoop, FakeProvider, MemoryStager]:
    gateway, provider = make_gateway(*outcomes, script=script)
    gateway.primary = "global"  # as dev runs every tier (baseline v0.8); Argon is priced there
    stager = MemoryStager()
    return BuildLoop(gateway, ledger, stager), provider, stager


def run(loop: BuildLoop, contract: Contract = DUMMY, entity: str = "item-1", **kw: Any) -> Any:
    return asyncio.run(loop.run(contract, Target(entity, "Mathematics"), **kw))


def kinds(ledger: MemoryLedger) -> list[str]:
    return [d.kind for d in ledger.decisions]


def test_the_exit_one_forced_repair_and_one_escalation(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    loop, provider, stager = make_loop(make_gateway, ledger, script=canned)

    outcome = run(loop)

    assert outcome.status == "staged"
    assert [(a.step, a.tier, len(a.violations)) for a in outcome.attempts] == [
        ("generate", "fill", 2),
        ("repair", "fill", 1),
        ("escalate", "author", 0),
    ]
    assert [r.model for r in provider.requests] == [
        "gemini-3.5-flash-lite", "gemini-3.5-flash-lite", "gemini-4-argon",
    ]  # fmt: skip
    (draft,) = stager.drafts
    assert draft.payload == {
        "title": "Domain of a function",
        "summary": "Every condition on x must hold.",
    }
    assert (draft.kind, draft.entity_type, draft.flags) == ("build_dummy", "dummy", ())
    assert draft.source_ref is not None
    assert draft.source_ref["kind"] == "text"
    # Every attempt is a ledger row for this entity; every broken rule a decision.
    assert [(r.entity_type, r.entity_id, r.status) for _, r, _ in ledger.rows] == [
        ("dummy", "item-1", "ok")
    ] * 3
    assert kinds(ledger) == ["validator_reject"] * 3 + ["model_route"]
    rejects = [d.alternatives for d in ledger.decisions[:3]]
    assert [(a["rule"], a["attempt"], a["step"]) for a in rejects if a] == [
        ("title_present", 1, "generate"),
        ("summary_sentence", 1, "generate"),
        ("summary_sentence", 2, "repair"),
    ]
    assert all(d.call_id is not None for d in ledger.decisions[:3])
    route = ledger.decisions[3].alternatives
    assert route == {"contract": "dummy_card", "from": "fill", "to": "author", "attempt": 3}
    assert outcome.cost_usd == sum((r.cost for _, r, _ in ledger.rows), Decimal(0))


def test_the_repair_prompt_carries_the_errors_the_previous_answer_and_the_request(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    loop, provider, _ = make_loop(make_gateway, ledger, script=canned)
    run(loop)

    repair = provider.requests[1].prompt
    assert repair.startswith("[[build_repair]]")
    assert "1. title: must not be empty (title_present)" in repair
    assert "2. summary: must be one sentence of 20 or more characters (summary_sentence)" in repair
    assert '{"title": "", "summary": "Too short"}' in repair  # the previous answer
    assert "Write a review card for the item item-1 in Mathematics." in repair  # the request
    assert provider.requests[1].response_schema == DummyCard.model_json_schema()


def test_a_draft_that_never_passes_goes_to_the_human_queue_after_one_escalation(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    loop, provider, stager = make_loop(make_gateway, ledger, script=canned)

    outcome = run(loop, entity="stubborn-1")

    assert outcome.status == "human"
    assert [a.step for a in outcome.attempts] == ["generate", "repair", "escalate"]
    assert len(provider.requests) == 3  # the loop ends: escalation at most once
    (draft,) = stager.drafts
    assert draft.payload == {"title": "", "summary": "no"}
    assert [(f["code"], f["attempt"]) for f in draft.flags] == [
        ("title_present", 3), ("summary_sentence", 3),
    ]  # fmt: skip
    assert kinds(ledger).count("model_route") == 1


def test_without_an_escalation_tier_two_failures_go_to_the_human_queue(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    loop, provider, stager = make_loop(make_gateway, ledger, script=canned)
    contract = Contract(**{**DUMMY.__dict__, "escalate_to": None})

    outcome = run(loop, contract)

    assert (outcome.status, len(outcome.attempts), len(provider.requests)) == ("human", 2, 2)
    assert "model_route" not in kinds(ledger)
    assert stager.drafts[0].flags[0]["attempt"] == 2


def test_a_good_first_answer_is_staged_with_one_call_and_no_decisions(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    loop, provider, stager = make_loop(make_gateway, ledger, json_response(GOOD))

    outcome = run(loop)

    assert (outcome.status, len(outcome.attempts), len(provider.requests)) == ("staged", 1, 1)
    assert ledger.decisions == []
    assert stager.drafts[0].payload == GOOD


def test_output_that_is_not_the_schema_is_a_failed_check_and_is_repaired(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    junk = ProviderResponse("not json", "STOP", 10, 0, 2, 0)
    loop, _, stager = make_loop(make_gateway, ledger, junk, json_response(GOOD))

    outcome = run(loop)

    assert [(a.step, [v.rule for v in a.violations]) for a in outcome.attempts] == [
        ("generate", ["schema"]),
        ("repair", []),
    ]
    assert outcome.attempts[0].call_id is not None  # the failed call's ledger row is cited
    assert ledger.decisions[0].call_id == outcome.attempts[0].call_id
    assert stager.drafts[0].payload == GOOD


def test_unreadable_output_reaches_faculty_as_raw_text(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    junk = ProviderResponse("not json", "STOP", 10, 0, 2, 0)
    loop, _, stager = make_loop(make_gateway, ledger, junk)

    assert run(loop).status == "human"
    assert stager.drafts[0].payload == {"raw_output": "not json"}


def test_withheld_or_truncated_output_is_a_failed_check(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    blocked = ProviderResponse("", "SAFETY", 10, 0, 0, 0)
    cut = ProviderResponse('{"title": "x', "MAX_TOKENS", 10, 0, 4096, 0)
    loop, _, _ = make_loop(make_gateway, ledger, blocked, cut, json_response(GOOD))

    outcome = run(loop)

    assert [[v.rule for v in a.violations] for a in outcome.attempts] == [
        ["blocked"], ["truncated"], [],
    ]  # fmt: skip
    assert outcome.status == "staged"


def test_a_budget_stop_is_not_human_work(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    gateway, provider = make_gateway(json_response(GOOD), daily_cap="0")
    gateway.primary = "global"
    stager = MemoryStager()

    with pytest.raises(BudgetExceeded):
        run(BuildLoop(gateway, ledger, stager))
    assert (stager.drafts, provider.requests) == ([], [])
    assert kinds(ledger) == ["budget_stop"]  # the gateway's own decision, nothing for faculty


def test_an_entity_already_waiting_for_review_is_skipped(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    loop, provider, stager = make_loop(make_gateway, ledger, script=canned)
    first = run(loop)
    again = run(loop)

    assert (first.status, again.status) == ("staged", "skipped")
    assert (again.attempts, again.item_id) == ((), None)
    assert len(provider.requests) == 3
    assert len(stager.drafts) == 1


def test_the_contract_checks_the_schema_then_every_rule() -> None:
    assert DUMMY.check(GOOD) == []
    assert [v.rule for v in DUMMY.check({"title": ""})] == ["schema"]
    assert [v.rule for v in DUMMY.check({"title": "", "summary": "x"})] == [
        "title_present", "summary_sentence",
    ]  # fmt: skip
    kind = DUMMY.kind()  # a faculty edit passes the same checks
    assert kind.name == "build_dummy"
    assert kind.validate(GOOD) == []
    assert kind.validate({"title": "t", "summary": "short"}) == [
        "summary: must be one sentence of 20 or more characters (summary_sentence)"
    ]
    assert summary_sentence({"summary": "No full stop at the end here"}) == [
        Violation("summary_sentence", "summary", "must be one sentence of 20 or more characters")
    ]


def test_a_contract_runs_as_a_pipeline_step(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    loop, _, stager = make_loop(make_gateway, ledger, script=canned)
    run_id = uuid.uuid4()
    context = StepContext(
        run_id=run_id,
        step="L1.core",
        scope="node",
        entity_id="MAT.FUNC.DOMAIN",
        subject="Mathematics",
        attempt=1,
        prompt_version="v1",
        run_cap_usd=Decimal("2"),
    )

    async def step() -> StepResult:
        return await step_handler(DUMMY, loop)(context)

    result = asyncio.run(step())

    assert result.layer_state == "staged"
    assert result.output["status"] == "staged"
    assert result.output["attempts"] == 3
    draft = stager.drafts[0]
    assert (draft.layer, draft.scope_type, draft.scope_id, draft.concept_id) == (
        "L1.core", "node", "MAT.FUNC.DOMAIN", "MAT.FUNC.DOMAIN",
    )  # fmt: skip
    assert {r.run_id for _, r, _ in ledger.rows} == {str(run_id)}
    subject = target_of(
        StepContext(run_id, "vocab_lock", "subject", "Mathematics", "Mathematics", 1, "v1", None)
    )
    assert (subject.concept_id, subject.scope_type) == (None, "subject")


def test_each_run_is_a_span_counting_attempts_repairs_and_escalations(
    make_gateway: GatewayFactory, ledger: MemoryLedger
) -> None:
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    gateway, _ = make_gateway(script=canned)
    gateway.primary = "global"
    loop = BuildLoop(gateway, ledger, MemoryStager(), provider.get_tracer("test"))

    run(loop, entity="stubborn-2")

    (span,) = exporter.get_finished_spans()
    assert span.name == "build.run"
    attributes = dict(span.attributes or {})
    assert {k: attributes[k] for k in attributes if k != "kshitij.build.cost_usd"} == {
        "kshitij.build.contract": "dummy_card",
        "kshitij.build.status": "human",
        "kshitij.build.attempts": 3,
        "kshitij.build.repaired": True,
        "kshitij.build.escalated": True,
    }
