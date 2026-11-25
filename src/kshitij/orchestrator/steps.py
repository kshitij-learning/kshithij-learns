"""The step contract (B07): what the engine hands a step handler and what it expects back.

A handler does one step for one node (or one subject) and says whether its output is
`approved` (a system step, such as compiling cards) or `staged` (generated content that waits
for faculty review). Real handlers arrive with B18 onwards; the dummy ones drive B07's exit.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID


@dataclass(frozen=True)
class StepContext:
    run_id: UUID
    step: str
    scope: Literal["node", "subject"]
    entity_id: str
    subject: str
    attempt: int
    prompt_version: str
    run_cap_usd: Decimal | None  # pass to gateway calls as Call(run_cap_usd=...)


@dataclass(frozen=True)
class StepResult:
    layer_state: Literal["approved", "staged"] = "approved"
    output: dict[str, Any] = field(default_factory=dict)


Handler = Callable[[StepContext], Awaitable[StepResult]]


async def dummy(context: StepContext) -> StepResult:
    return StepResult("approved", {"step": context.step, "entity": context.entity_id})


DUMMY_HANDLERS: dict[str, Handler] = {
    "dummy_a": dummy,
    "dummy_b": dummy,
    "dummy_c": dummy,
}
