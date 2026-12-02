"""The build loop over HTTP (baseline §12; B18 decision 6), ops and admin only.

GET /v1/build/contracts lists the registered contracts. POST /v1/build/{contract}/run runs one
entity now and returns every attempt; it is for trying a contract by hand, while pipelines run
contracts through `build.pipeline.step_handler`. Honours Idempotency-Key.
"""

import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request
from pydantic import Field

from kshitij.build.contract import Contract, Target
from kshitij.build.loop import BuildLoop, Outcome
from kshitij.kernel.auth import Principal, require_roles
from kshitij.kernel.errors import ApiError
from kshitij.kernel.models import StrictModel, Usd
from kshitij.llm.api import to_api_error
from kshitij.llm.types import LlmError
from kshitij.resilience import BulkheadFull, CircuitOpen, IdempotencyConflict, TimedOut
from kshitij.resilience.idempotency import Idempotency, fingerprint

router = APIRouter(prefix="/v1/build", tags=["build"])
Ops = Annotated[Principal, Depends(require_roles("ops", "admin"))]


class ContractOut(StrictModel):
    name: str
    description: str
    task: str
    version: str
    tier: str
    escalate_to: str | None
    entity_type: str
    review_kind: str
    rules: list[str]


class ContractsOut(StrictModel):
    contracts: list[ContractOut]


class BuildRunIn(StrictModel):
    entity_id: str = Field(min_length=1, max_length=200)
    subject: str = Field(min_length=1, max_length=100)
    concept_id: str | None = None
    run_cap_usd: Decimal | None = Field(default=None, gt=0)


class ViolationOut(StrictModel):
    rule: str
    field: str
    message: str


class AttemptOut(StrictModel):
    number: int
    step: Literal["generate", "repair", "escalate"]
    tier: str
    call_id: UUID | None
    cost_usd: Usd
    cached: bool
    violations: list[ViolationOut]


class BuildRunOut(StrictModel):
    contract: str
    entity_id: str
    status: Literal["staged", "human", "skipped"]
    item_id: UUID | None
    cost_usd: Usd
    attempts: list[AttemptOut]


def _contracts(request: Request) -> dict[str, Contract]:
    return request.app.state.contracts  # type: ignore[no-any-return]


def _out(outcome: Outcome) -> BuildRunOut:
    return BuildRunOut(
        contract=outcome.contract,
        entity_id=outcome.entity_id,
        status=outcome.status,
        item_id=outcome.item_id,
        cost_usd=outcome.cost_usd,
        attempts=[
            AttemptOut(
                number=a.number,
                step=a.step,
                tier=a.tier,
                call_id=a.call_id,
                cost_usd=a.cost_usd,
                cached=a.cached,
                violations=[ViolationOut(**v.__dict__) for v in a.violations],
            )
            for a in outcome.attempts
        ],
    )


@router.get("/contracts", response_model=ContractsOut)
async def contracts(request: Request, _: Ops) -> ContractsOut:
    return ContractsOut(
        contracts=[
            ContractOut(
                name=c.name,
                description=c.description,
                task=c.task,
                version=c.version,
                tier=c.tier,
                escalate_to=c.escalate_to,
                entity_type=c.entity_type,
                review_kind=c.review_kind,
                rules=[getattr(r, "__name__", repr(r)) for r in c.rules],
            )
            for c in _contracts(request).values()
        ]
    )


@router.post("/{contract}/run", response_model=BuildRunOut)
async def run(
    contract: str,
    body: BuildRunIn,
    request: Request,
    principal: Ops,
    idempotency_key: Annotated[str | None, Header(max_length=200)] = None,
) -> BuildRunOut:
    """Run one entity through the loop now: generate, check, repair once, escalate once,
    then stage it for review or put it in the human queue. An entity already waiting for
    review is skipped."""
    found = _contracts(request).get(contract)
    if found is None:
        raise ApiError(404, "not_found", f"no build contract {contract!r}")
    loop: BuildLoop = request.app.state.build
    target = Target(entity_id=body.entity_id, subject=body.subject, concept_id=body.concept_id)
    run_id = f"build:{datetime.datetime.now(datetime.UTC):%Y%m%dT%H%M%S}:{body.entity_id}"

    async def go() -> str:  # stored as JSON, so a replay returns the first run's trace
        return _out(await loop.run(found, target, run_id, body.run_cap_usd)).model_dump_json()

    try:
        if idempotency_key is None:
            return BuildRunOut.model_validate_json(await go())
        idempotency: Idempotency = request.app.state.idempotency
        stored = await idempotency.run(
            f"{principal.user_id}:POST /v1/build/{contract}/run:{idempotency_key}",
            fingerprint(body.model_dump(mode="json")),
            go,
        )
        return BuildRunOut.model_validate_json(stored)
    except IdempotencyConflict as exc:
        raise ApiError(409, "idempotency_conflict", str(exc)) from exc
    except (LlmError, CircuitOpen, BulkheadFull, TimedOut) as exc:
        raise to_api_error(exc) from exc
