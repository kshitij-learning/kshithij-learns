"""What every layer spec shares (B20 onwards): the spec itself, its errors and flags, and the
concept reads both `specs` and `cardspecs` use. Kept apart so `cardspecs` can import it
without importing `specs`, which registers `cardspecs`' layers."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from kshitij.build.contract import Context
from kshitij.llm.routing import Tier
from kshitij.review.model import Conn, Item, ReviewError


class LayerError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status, self.code = status, code


@dataclass(frozen=True)
class Prepared:
    """One concept's build input: the context and rules for a model call, or a payload to
    stage as it is (`direct`), and this run's own flags."""

    context: Context
    rules: tuple[Any, ...]
    flags: tuple[dict[str, Any], ...] = ()
    direct: dict[str, Any] | None = None


@dataclass(frozen=True)
class Spec:
    layer: str
    kind: str
    entity: str
    tier: Tier
    schema: type[BaseModel]
    after: str | None
    approved_sql: str  # concept ids approved in this layer, among %s
    prepare: Callable[[Conn, str], Awaitable[Prepared]]
    record: Callable[[Conn, str], Awaitable[dict[str, Any] | None]]
    validate: Callable[[dict[str, Any]], list[str]]
    apply: Callable[[Conn, Item], Awaitable[None]]
    # Overrides the gateway's 60 s per call (v0.41: L6+7, L8 and the back-links write long
    # answers, and an Argon repair of one ran past 60 s live on 11 Dec).
    timeout_seconds: float | None = None
    version: str = "v1"  # the prompt's version (v0.44: L6+7 is on v2)

    @property
    def prompt_version(self) -> str:
        return f"{self.kind}/{self.version}"


def flag(code: str, message: str) -> dict[str, Any]:
    return {"code": code, "field": "$", "message": message}


@dataclass(frozen=True)
class Node:
    concept_id: str
    name: str
    subject: str
    path: str
    phrasings: list[str]


async def node(conn: Conn, concept_id: str) -> Node:
    row = await (
        await conn.execute(
            "SELECT c.name, c.subject, coalesce(c.typical_phrasing, '[]'::jsonb), "
            "m.chapter, m.topic_group, "
            "(SELECT name FROM concept_nodes WHERE concept_id = m.chapter), "
            "(SELECT name FROM concept_nodes WHERE concept_id = m.topic_group), "
            "(SELECT name FROM concept_nodes WHERE concept_id = c.parent_id) "
            "FROM concept_nodes c JOIN node_manifest m USING (concept_id) "
            "WHERE c.concept_id = %s",
            (concept_id,),
        )
    ).fetchone()
    if row is None:
        raise LayerError(404, "not_found", f"{concept_id!r} is not in the manifest")
    path = " > ".join(str(p) for p in (row[5] or row[3], row[6] or row[4], row[7]) if p)
    return Node(concept_id, str(row[0]), str(row[1]), path, [str(p) for p in row[2]])


async def locked(conn: Conn, concept_id: str) -> None:
    found = await (
        await conn.execute(
            "SELECT 1 FROM node_manifest m JOIN manifest_locks l USING (subject) "
            "WHERE m.concept_id = %s",
            (concept_id,),
        )
    ).fetchone()
    if found is None:
        raise ReviewError(f"{concept_id} is not in a locked manifest")


def parse(schema: type[BaseModel], item: Item) -> dict[str, Any]:
    data = schema.model_validate(item.final).model_dump(mode="json")
    if data["concept_id"] != item.entity_id:
        raise ReviewError(f"concept_id: must stay {item.entity_id!r}")
    return data


def checked(schema: type[BaseModel], rules: Callable[[str], tuple[Any, ...]]) -> Any:
    """A faculty edit passes the same checks as the model's output (B18)."""

    def validate(payload: dict[str, Any]) -> list[str]:
        try:
            data = schema.model_validate(payload).model_dump(mode="json")
        except ValueError as exc:
            return [" ".join(str(exc).split())]
        return [v.text() for rule in rules(data["concept_id"]) for v in rule(data)]

    return validate
