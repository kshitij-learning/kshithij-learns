"""Review items, actions and kinds (baseline §11; B08).

A kind is registered by the brick that owns the content (graph nodes at B10, layers from B20):
its validator checks an edited or approved payload, and its optional `apply` hook writes the
approved content where it belongs, inside the same transaction as the review action.
"""

import datetime
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal, get_args
from uuid import UUID

from psycopg import AsyncConnection

Conn = AsyncConnection[tuple[Any, ...]]
ItemState = Literal["pending", "approved", "edited", "rejected"]
ActionName = Literal["approve", "edit", "reject"]
# Why faculty rejected a draft (baseline v0.13); the free-text reason is required as well.
RejectCode = Literal[
    "factually_wrong",
    "off_syllabus",
    "wrong_concept",
    "source_mismatch",
    "duplicate",
    "unclear_wording",
    "incomplete",
    "other",
]
REJECT_CODES: tuple[str, ...] = get_args(RejectCode)


class ReviewError(ValueError):
    """A submission or action that is invalid in itself (HTTP 422)."""


class ReviewConflict(Exception):
    """The item is not in a state that allows this (HTTP 409): decided, stale or duplicate."""


class UnknownItem(LookupError):
    pass


@dataclass(frozen=True)
class Draft:
    """What a producer submits for review. `layer` with `scope_type` and `scope_id` names the
    layer_status row this item decides; leave all three unset when it decides none."""

    kind: str
    subject: str
    entity_type: str
    entity_id: str
    payload: dict[str, Any]
    submitted_by: str
    layer: str | None = None
    scope_type: Literal["node", "subject"] | None = None
    scope_id: str | None = None
    concept_id: str | None = None
    source_ref: dict[str, Any] | None = None
    flags: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class Item:
    item_id: UUID
    kind: str
    subject: str
    layer: str | None
    scope_type: str | None
    scope_id: str | None
    concept_id: str | None
    entity_type: str
    entity_id: str
    draft: dict[str, Any]
    source_ref: dict[str, Any] | None
    flags: list[Any]
    final: dict[str, Any] | None
    state: str
    version: int
    submitted_by: str
    created_at: datetime.datetime
    decided_by: str | None
    decided_at: datetime.datetime | None


ITEM_COLUMNS = (
    "item_id, kind, subject, layer, scope_type, scope_id, concept_id, entity_type, entity_id, "
    "draft, source_ref, flags, final, state, version, submitted_by, created_at, decided_by, "
    "decided_at"
)


@dataclass(frozen=True)
class Action:
    action_id: UUID
    action: str
    version: int
    actor: str
    diff: list[dict[str, Any]] | None
    reason: str | None
    reason_code: str | None
    created_at: datetime.datetime


ACTION_COLUMNS = "action_id, action, version, actor, diff, reason, reason_code, created_at"

Validator = Callable[[dict[str, Any]], list[str]]
Apply = Callable[[Conn, Item], Awaitable[None]]


@dataclass(frozen=True)
class ReviewKind:
    name: str
    validate: Validator
    apply: Apply | None = None


def _dummy_validate(payload: dict[str, Any]) -> list[str]:
    text = payload.get("text")
    if not isinstance(text, str) or not text.strip():
        return ["text: a non-empty string is required"]
    return []


# The one kind B08 ships, to prove the mechanism; real kinds arrive with their bricks.
DUMMY_KINDS = {"dummy": ReviewKind("dummy", _dummy_validate)}
