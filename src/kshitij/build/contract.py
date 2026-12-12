"""The per-step contract (baseline §6.2; B18).

A contract says, for one build step: which prompt and tier generate it, which schema the
output must match, how its context is read (always a database query, never a growing
conversation), which rules it must pass, where it escalates, and which review kind stages
it. The same rules check the model's output and a faculty edit, so nothing is approved that
fails them.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel

from kshitij.llm.routing import ThinkingLevel, Tier
from kshitij.llm.types import Document
from kshitij.review.model import ReviewKind


@dataclass(frozen=True)
class Violation:
    """One failed check: which rule, on which field, and why."""

    rule: str
    field: str
    message: str

    def text(self) -> str:
        return f"{self.field}: {self.message} ({self.rule})"


Rule = Callable[[dict[str, Any]], list[Violation]]
# An async check after the rules pass, such as an independent solve (L8, v0.42).
Verify = Callable[[dict[str, Any]], Awaitable[list[Violation]]]


@dataclass(frozen=True)
class Target:
    """What one run builds: the entity, its subject and, for layer steps, the layer it
    decides."""

    entity_id: str
    subject: str
    concept_id: str | None = None
    layer: str | None = None
    scope_type: Literal["node", "subject"] | None = None
    scope_id: str | None = None


@dataclass(frozen=True)
class Context:
    """The prompt's variables, read from the database, and where they came from."""

    variables: dict[str, str]
    source_ref: dict[str, Any] | None = None
    inputs_ref: tuple[str, ...] = ()
    documents: tuple[Document, ...] = ()  # sent with every attempt, the repair included


ContextReader = Callable[[Target], Awaitable[Context]]


@dataclass(frozen=True)
class Contract:
    name: str
    task: str
    version: str
    tier: Tier
    schema: type[BaseModel]
    entity_type: str
    review_kind: str
    context: ContextReader
    rules: tuple[Rule, ...] = ()
    escalate_to: Tier | None = "author"  # §5: Gemini 4 Argon is the repair loop's target
    repair_task: str = "build_repair"
    repair_version: str = "v1"
    description: str = ""
    thinking_level: ThinkingLevel | None = None  # the tier's unless set (B12: low)
    timeout_seconds: float | None = None  # the gateway's 60 s unless set (v0.35: edges 150 s)
    # Runs only on output that passed the rules; its failures are repaired and escalated like
    # theirs (v0.42: L8's key solve). A faculty edit is checked by the rules only.
    verify: Verify | None = None
    fresh: bool = False  # every call skips the result cache (v0.42: a re-run after a rejection)
    extra: dict[str, Any] = field(default_factory=dict)

    def check(self, payload: dict[str, Any]) -> list[Violation]:
        """The schema, then every rule; an empty list means it passes."""
        try:
            data = self.schema.model_validate(payload).model_dump(mode="json")
        except ValueError as exc:  # pydantic's ValidationError is a ValueError
            return [Violation("schema", "$", " ".join(str(exc).split()))]
        return [v for rule in self.rules for v in rule(data)]

    def kind(self) -> ReviewKind:
        """The review kind that stages this contract's output: a faculty edit must pass the
        same checks as the model's."""
        return ReviewKind(self.review_kind, lambda p: [v.text() for v in self.check(p)])
