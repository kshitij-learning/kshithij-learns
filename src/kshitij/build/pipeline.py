"""A contract as a B07 step handler, so build steps plug straight into the pipelines.

The step's layer, scope and entity become the review item's, so approving the item sets the
layer `approved` (B08). Staged and human-queue outcomes both report `staged`: either way the
step waits for faculty. A budget stop or an outage propagates and the engine retries the step
or holds the run (B18 decision 4).
"""

from collections.abc import Callable

from kshitij.build.contract import Contract, Target
from kshitij.build.loop import BuildLoop
from kshitij.orchestrator.steps import Handler, StepContext, StepResult


def target_of(context: StepContext) -> Target:
    return Target(
        entity_id=context.entity_id,
        subject=context.subject,
        concept_id=context.entity_id if context.scope == "node" else None,
        layer=context.step,
        scope_type=context.scope,
        scope_id=context.entity_id,
    )


def step_handler(
    contract: Contract,
    loop: BuildLoop,
    target: Callable[[StepContext], Target] = target_of,
) -> Handler:
    async def handle(context: StepContext) -> StepResult:
        outcome = await loop.run(
            contract, target(context), str(context.run_id), context.run_cap_usd
        )
        return StepResult(
            "staged",
            {
                "contract": contract.name,
                "status": outcome.status,
                "item_id": str(outcome.item_id) if outcome.item_id else None,
                "attempts": len(outcome.attempts),
                "cost_usd": str(outcome.cost_usd),
            },
        )

    return handle
