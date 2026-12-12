"""The build loop (baseline §6.2; B18).

For one contract and one entity: generate on the contract's tier; check the output; if it
fails, repair once (the same request, with the numbered failures and the previous answer);
if that fails, generate once on the escalation tier; then stage the result for faculty
review, or, if it still fails, put it in the same review queue flagged with every failure
(the human queue, decision 2). At most three model calls. A contract may add an async
`verify` that runs on output that passed its rules (v0.42: L8's independent key solve); its
failures are repaired and escalated the same way.

Every call is a ledger row through the gateway (budget, breaker, retry, result cache). Every
broken rule is a `validator_reject` decision and an escalation is a `model_route` decision
(decision 3). A budget stop, an open breaker or a provider failure is not human work: it
propagates, so the pipeline retries or resumes the step later (decision 4). An entity that
already waits for review is left alone (decision 5).
"""

import json
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal, Protocol
from uuid import UUID

from opentelemetry import trace

from kshitij.build.contract import Context, Contract, Target, Violation
from kshitij.llm.gateway import Call, Gateway
from kshitij.llm.ledger import Decision, LedgerStore
from kshitij.llm.prompts import load_prompt
from kshitij.llm.routing import Tier
from kshitij.llm.types import ModelBlocked, OutputTruncated, SchemaInvalid
from kshitij.review.model import Draft

Step = Literal["generate", "repair", "escalate"]
Status = Literal["staged", "human", "skipped"]
BY = "build-loop"


class Stager(Protocol):
    async def pending(self, kind: str, entity_type: str, entity_id: str) -> bool: ...
    async def submit(self, draft: Draft) -> UUID: ...


@dataclass(frozen=True)
class Attempt:
    number: int
    step: Step
    tier: Tier
    call_id: UUID | None
    cost_usd: Decimal
    cached: bool
    violations: tuple[Violation, ...]

    @property
    def passed(self) -> bool:
        return not self.violations


@dataclass(frozen=True)
class Outcome:
    contract: str
    entity_id: str
    status: Status
    item_id: UUID | None
    attempts: tuple[Attempt, ...] = ()

    @property
    def cost_usd(self) -> Decimal:
        return sum((a.cost_usd for a in self.attempts), Decimal(0))


@dataclass
class _Run:
    contract: Contract
    target: Target
    context: Context
    run_id: str | None
    run_cap_usd: Decimal | None
    attempts: list[Attempt] = field(default_factory=list)
    output: dict[str, Any] | None = None  # the last attempt's output, if it parsed
    text: str = ""  # the last raw output


def numbered(violations: tuple[Violation, ...]) -> str:
    return "\n".join(f"{i}. {v.text()}" for i, v in enumerate(violations, 1))


class BuildLoop:
    def __init__(
        self,
        gateway: Gateway,
        ledger: LedgerStore,
        stager: Stager,
        tracer: trace.Tracer | None = None,
    ) -> None:
        self.gateway = gateway
        self.ledger = ledger
        self.stager = stager
        self.tracer = tracer or trace.get_tracer("kshitij.build")

    async def run(
        self,
        contract: Contract,
        target: Target,
        run_id: str | None = None,
        run_cap_usd: Decimal | None = None,
    ) -> Outcome:
        """One entity through the loop, as one `build.run` span whose attributes count the
        attempts, repairs, escalations and human routings per contract (§10)."""
        with self.tracer.start_as_current_span("build.run") as span:
            span.set_attribute("kshitij.build.contract", contract.name)
            outcome = await self._run(contract, target, run_id, run_cap_usd)
            steps = [a.step for a in outcome.attempts]
            span.set_attribute("kshitij.build.status", outcome.status)
            span.set_attribute("kshitij.build.attempts", len(steps))
            span.set_attribute("kshitij.build.repaired", "repair" in steps)
            span.set_attribute("kshitij.build.escalated", "escalate" in steps)
            span.set_attribute("kshitij.build.cost_usd", float(outcome.cost_usd))
            return outcome

    async def _run(
        self,
        contract: Contract,
        target: Target,
        run_id: str | None,
        run_cap_usd: Decimal | None,
    ) -> Outcome:
        if await self.stager.pending(contract.review_kind, contract.entity_type, target.entity_id):
            return Outcome(contract.name, target.entity_id, "skipped", None)
        run = _Run(contract, target, await contract.context(target), run_id, run_cap_usd)

        last = await self._attempt(run, "generate", contract.task, contract.version, contract.tier,
                                   run.context.variables)  # fmt: skip
        if not last.passed:
            request = load_prompt(contract.task, contract.version).render(run.context.variables)
            last = await self._attempt(
                run,
                "repair",
                contract.repair_task,
                contract.repair_version,
                contract.tier,
                {"request": request, "previous": run.text, "errors": numbered(last.violations)},
            )
        if not last.passed and contract.escalate_to is not None:
            await self._escalation(run, contract.escalate_to)
            last = await self._attempt(run, "escalate", contract.task, contract.version,
                                       contract.escalate_to, run.context.variables)  # fmt: skip
        status: Status = "staged" if last.passed else "human"
        item_id = await self._stage(run, last)
        return Outcome(contract.name, target.entity_id, status, item_id, tuple(run.attempts))

    async def _attempt(
        self, run: _Run, step: Step, task: str, version: str, tier: Tier, variables: dict[str, str]
    ) -> Attempt:
        contract = run.contract
        call = Call(
            task=task,
            version=version,
            tier=tier,
            variables=variables,
            schema=contract.schema,
            run_id=run.run_id,
            run_cap_usd=run.run_cap_usd,
            entity_type=contract.entity_type,
            entity_id=run.target.entity_id,
            documents=run.context.documents,
            thinking_level=contract.thinking_level,
            timeout_seconds=contract.timeout_seconds,
            wait_for_slot=True,  # offline build work queues for its tier (B24)
            fresh=contract.fresh,
        )
        call_id: UUID | None
        cost, cached = Decimal(0), False
        try:
            result = await self.gateway.generate(call)
        except SchemaInvalid as exc:
            call_id, run.text = exc.call_id, exc.text
            run.output = _parsed(exc.text)
            violations = [Violation("schema", "$", " ".join(exc.errors.split()))]
        except (ModelBlocked, OutputTruncated) as exc:
            call_id, run.text, run.output = exc.call_id, "", None
            rule = "blocked" if isinstance(exc, ModelBlocked) else "truncated"
            violations = [Violation(rule, "$", str(exc))]
        else:
            call_id, cost, cached = result.call_id, result.cost_usd, result.cached
            run.text = result.text
            run.output = result.data
            violations = contract.check(result.data)
            if not violations and contract.verify is not None:
                violations = await contract.verify(result.data)
        attempt = Attempt(
            len(run.attempts) + 1, step, tier, call_id, cost, cached, tuple(violations)
        )
        run.attempts.append(attempt)
        for v in violations:
            await self.ledger.record_decision(
                Decision(
                    kind="validator_reject",
                    entity_type=contract.entity_type,
                    entity_id=run.target.entity_id,
                    outcome="rejected",
                    reason=v.text(),
                    alternatives={
                        "contract": contract.name,
                        "rule": v.rule,
                        "field": v.field,
                        "attempt": attempt.number,
                        "step": step,
                        "tier": tier,
                    },
                    inputs_ref=run.context.inputs_ref,
                    prompt_version=version,
                    call_id=call_id,
                )
            )
        return attempt

    async def _escalation(self, run: _Run, to: Tier) -> None:
        await self.ledger.record_decision(
            Decision(
                kind="model_route",
                entity_type=run.contract.entity_type,
                entity_id=run.target.entity_id,
                outcome="escalated",
                reason=f"{len(run.attempts)} attempts failed validation on {run.contract.tier}",
                alternatives={
                    "contract": run.contract.name,
                    "from": run.contract.tier,
                    "to": to,
                    "attempt": len(run.attempts) + 1,
                },
                inputs_ref=run.context.inputs_ref,
                prompt_version=run.contract.version,
            )
        )

    async def _stage(self, run: _Run, last: Attempt) -> UUID:
        contract, target = run.contract, run.target
        # The last attempt's output, so the flags describe what faculty see.
        payload = run.output if run.output is not None else {"raw_output": run.text}
        flags = tuple(
            {"code": v.rule, "field": v.field, "message": v.text(), "attempt": last.number}
            for v in last.violations
        )
        return await self.stager.submit(
            Draft(
                kind=contract.review_kind,
                subject=target.subject,
                entity_type=contract.entity_type,
                entity_id=target.entity_id,
                payload=payload,
                submitted_by=BY,
                layer=target.layer,
                scope_type=target.scope_type,
                scope_id=target.scope_id,
                concept_id=target.concept_id,
                source_ref=run.context.source_ref,
                flags=flags,
            )
        )


def _parsed(text: str) -> dict[str, Any] | None:
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None
