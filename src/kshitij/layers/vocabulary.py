"""The per-subject trigger vocabulary and its lock (baseline §15.5 B22; doc 10 Step 0).

Decided with the owner on 9 Dec 2026 (baseline v0.37):

- **Built from approved L9 templates.** One model call (reason tier) reads the snake_case
  `required_components` of every template in a scope and proposes the tokens to lock, each
  with a definition, and an alias for each template token it merges into another.
- **Version 1 comes from the pilot chapter**, not from all of the subject's concepts (a
  deviation from doc 10, which builds it across every node). A later chapter whose templates
  use tokens outside the lock proposes an addition: the next version repeats every earlier
  token unchanged and adds the new ones. A locked version never changes (DB triggers).
- **The lock is a review item, not a Studio page.** The proposal is staged as one
  `vocabulary` item per subject; faculty edit the list in the generic form, and approving it
  locks the version. Approval also rewrites the scope's templates through the aliases.
- **The gate:** a proposal needs every concept in scope to have approved L9 templates; once
  a version is locked, a concept whose L9 waits for review (its tokens are outside the lock,
  so approval refuses it) counts too, and its draft's tokens are read.
"""

import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from pydantic import Field

from kshitij.build.contract import Context, Contract, Target, Violation
from kshitij.build.loop import BuildLoop, Outcome
from kshitij.kernel.models import StrictModel
from kshitij.layers import l9
from kshitij.layers.specs import LayerError, vocabulary
from kshitij.llm.gateway import Gateway
from kshitij.llm.ledger import Pool
from kshitij.review.model import Conn, Item, ReviewError, ReviewKind
from kshitij.review.queue import ReviewQueue

KIND = "vocabulary"
ENTITY = "trigger_vocabulary"


class Addition(StrictModel):
    token: str = Field(min_length=2, max_length=40)
    definition: str = Field(min_length=10, max_length=300)


class Alias(StrictModel):
    from_token: str = Field(min_length=2, max_length=40)
    to_token: str = Field(min_length=2, max_length=40)


class Proposal(StrictModel):
    subject: str = Field(min_length=1, max_length=40)
    scope_id: str = Field(min_length=1, max_length=120)
    additions: list[Addition] = Field(default=[], max_length=60)
    aliases: list[Alias] = Field(default=[], max_length=60)


def _v(rule: str, field: str, message: str) -> list[Violation]:
    return [Violation(rule, field, message)]


def named(subject: str, scope_id: str) -> Any:
    def rule(data: dict[str, Any]) -> list[Violation]:
        found: list[Violation] = []
        if data["subject"] != subject:
            found += _v("named", "subject", f"must be {subject!r}")
        if data["scope_id"] != scope_id:
            found += _v("named", "scope_id", f"must be {scope_id!r}")
        return found

    return rule


def well_formed(data: dict[str, Any]) -> list[Violation]:
    """Snake_case tokens, each added once and aliased at most once."""
    found: list[Violation] = []
    added = [a["token"] for a in data["additions"]]
    found += [
        Violation("token_name", "additions", f"{t!r} is not snake_case")
        for t in added
        if not l9.TOKEN.match(t)
    ]
    if len(set(added)) != len(added):
        found += _v("well_formed", "additions", "a token is added twice")
    froms = [a["from_token"] for a in data["aliases"]]
    if len(set(froms)) != len(froms):
        found += _v("well_formed", "aliases", "a token has two aliases")
    found += [
        Violation("well_formed", "aliases", f"{a['from_token']!r} is aliased to itself")
        for a in data["aliases"]
        if a["from_token"] == a["to_token"]
    ]
    return found


def covers(locked: set[str], used: set[str]) -> Any:
    """Against the lock and the templates: no locked token proposed again, every alias
    points at a kept token, and every template token is kept or aliased exactly once."""

    def rule(data: dict[str, Any]) -> list[Violation]:
        found: list[Violation] = []
        added = {a["token"] for a in data["additions"]}
        kept = locked | added
        found += [
            Violation("covers", "additions", f"{t!r} is already locked")
            for t in sorted(added & locked)
        ]
        aliased = {a["from_token"] for a in data["aliases"]}
        for a in data["aliases"]:
            if a["to_token"] not in kept:
                found += _v("covers", "aliases", f"{a['to_token']!r} is neither added nor locked")
            if a["from_token"] not in used:
                found += _v("covers", "aliases", f"{a['from_token']!r} is not a template token")
            if a["from_token"] in kept:
                found += _v(
                    "covers", "aliases", f"{a['from_token']!r} is kept, so it cannot be aliased"
                )
        missing = sorted(used - kept - aliased)
        if missing:
            found += _v("covers", "additions", f"add or alias: {', '.join(missing)}")
        if not added and not locked:
            found += _v("covers", "additions", "the first version needs at least one token")
        return found

    return rule


def validate(payload: dict[str, Any]) -> list[str]:
    """A faculty edit: the schema and the shape; the coverage needs the database, so approval
    checks it."""
    try:
        data = Proposal.model_validate(payload).model_dump(mode="json")
    except ValueError as exc:
        return [" ".join(str(exc).split())]
    return [v.text() for v in well_formed(data)]


@dataclass(frozen=True)
class Scope:
    subject: str
    scope_id: str
    concepts: list[str]
    version: int
    locked: dict[str, str]
    used: dict[str, list[str]]  # template token -> the concepts using it
    slots: dict[str, list[str]]  # concept -> its templates' slots


async def gather(conn: Conn, scope_id: str, concepts: list[str], subject: str) -> Scope:
    """The tokens of the scope's approved templates, and of drafts waiting for review once a
    version is locked; refuses a concept with neither (409 `l9_not_approved`)."""
    version, locked = await vocabulary(conn, subject)
    used: dict[str, list[str]] = {}
    slots: dict[str, list[str]] = {}
    rows = await (
        await conn.execute(
            "SELECT concept_id, required_components, parameter_slots FROM question_type_templates "
            "WHERE faculty_approved AND concept_id = ANY(%s) ORDER BY concept_id, position",
            (concepts,),
        )
    ).fetchall()
    templates = [(str(r[0]), list(r[1] or []), list(r[2] or [])) for r in rows]
    if version:
        pending = await (
            await conn.execute(
                "SELECT entity_id, draft FROM review_items WHERE kind = %s AND state = 'pending' "
                "AND entity_id = ANY(%s)",
                (l9.KIND, concepts),
            )
        ).fetchall()
        for cid, draft in pending:
            templates += [
                (
                    str(cid),
                    list(t.get("required_components", [])),
                    list(t.get("parameter_slots", [])),
                )
                for t in draft.get("templates", [])
            ]
    for cid, components, names in templates:
        for token in components:
            used.setdefault(str(token), [])
            if cid not in used[str(token)]:
                used[str(token)].append(cid)
        slots.setdefault(cid, []).extend(str(n) for n in names)
    without = [c for c in concepts if c not in slots]
    if without:
        raise LayerError(
            409,
            "l9_not_approved",
            "every concept in scope needs approved L9 "
            f"templates first; not yet: {', '.join(without)}",
        )
    return Scope(subject, scope_id, concepts, version, locked, used, slots)


def context(scope: Scope) -> Context:
    new = {t: cs for t, cs in sorted(scope.used.items()) if t not in scope.locked}
    variables = {
        "subject": scope.subject,
        "scope_id": scope.scope_id,
        "version": str(scope.version),
        "locked": "\n".join(f"- {t}: {d}" for t, d in scope.locked.items()) or "(none)",
        "tokens": "\n".join(
            f"TOKEN: {t} | used by {len(cs)} concept(s): {', '.join(cs)}" for t, cs in new.items()
        ),
        "slots": "\n".join(f"- {c}: {', '.join(dict.fromkeys(s))}" for c, s in scope.slots.items()),
    }
    shown = (
        f"{scope.subject} vocabulary from {scope.scope_id} (locked v{scope.version}, "
        f"{len(scope.locked)} tokens)\n\nNew template tokens ({len(new)}):\n{variables['tokens']}"
    )
    source = {"kind": "text", "title": f"Vocabulary sources for {scope.subject}", "text": shown}
    return Context(variables, source, tuple(f"concept:{c}" for c in scope.concepts))


@dataclass(frozen=True)
class Proposed:
    subject: str
    scope_id: str
    version: int  # the version approval will lock
    new_tokens: list[str]
    outcome: Outcome | None
    status: str
    reason: str = ""

    @property
    def cost_usd(self) -> Decimal:
        return self.outcome.cost_usd if self.outcome else Decimal(0)


class VocabularyBuilder:
    def __init__(self, pool: Pool, gateway: Gateway, queue: ReviewQueue, scope: Any) -> None:
        self.pool, self.gateway, self.queue, self.scope = pool, gateway, queue, scope

    async def propose(self, scope_id: str, cap: Decimal | None = None) -> Proposed:
        subject, concepts = await self.scope(scope_id)
        async with self.pool.connection() as conn:
            found = await gather(conn, scope_id, concepts, subject)
        new = sorted(t for t in found.used if t not in found.locked)
        if not new:
            raise LayerError(
                409,
                "nothing_new",
                f"every template token in {scope_id} is in "
                f"locked {subject} vocabulary v{found.version}",
            )

        async def read(_: Target) -> Context:
            return context(found)

        contract = Contract(
            name=KIND,
            task=KIND,
            version="v1",
            tier="reason",
            schema=Proposal,
            entity_type=ENTITY,
            review_kind=KIND,
            context=read,
            rules=(
                named(subject, scope_id),
                well_formed,
                covers(set(found.locked), set(found.used)),
            ),
            description=f"the {subject} trigger vocabulary",
        )
        loop = BuildLoop(self.gateway, self.gateway.ledger, self.queue)
        target = Target(subject, subject)
        outcome = await loop.run(contract, target, f"vocabulary:{subject}:{scope_id}", cap)
        reason = "pending review" if outcome.status == "skipped" else ""
        if outcome.status == "human":
            reason = "; ".join(v.text() for v in outcome.attempts[-1].violations)[:500]
        return Proposed(subject, scope_id, found.version + 1, new, outcome, outcome.status, reason)

    async def read(self, subject: str) -> dict[str, Any]:
        async with self.pool.connection() as conn:
            locks = await (
                await conn.execute(
                    "SELECT version, scope_id, concepts, aliases, approved_by, approved_at "
                    "FROM vocabulary_locks WHERE subject = %s ORDER BY version",
                    (subject,),
                )
            ).fetchall()
            version, tokens = await vocabulary(conn, subject)
            added = await (
                await conn.execute(
                    "SELECT token, added_in FROM trigger_vocabulary WHERE subject = %s "
                    "AND version = %s",
                    (subject, version),
                )
            ).fetchall()
            pending = await (
                await conn.execute(
                    "SELECT item_id FROM review_items WHERE kind = %s AND entity_id = %s "
                    "AND state = 'pending' ORDER BY created_at DESC LIMIT 1",
                    (KIND, subject),
                )
            ).fetchone()
        since = {str(r[0]): int(r[1]) for r in added}
        return {
            "subject": subject,
            "version": version,
            "tokens": [
                {"token": t, "definition": d, "added_in": since[t]} for t, d in tokens.items()
            ],
            "versions": [
                {
                    "version": r[0],
                    "scope_id": r[1],
                    "concepts": list(r[2]),
                    "aliases": r[3],
                    "approved_by": r[4],
                    "approved_at": r[5],
                }
                for r in locks
            ],
            "pending_item_id": pending[0] if pending else None,
        }


async def apply(conn: Conn, item: Item) -> None:
    """Approval locks the next version: every earlier token unchanged, the additions, and the
    scope's approved templates rewritten through the aliases."""
    if item.state == "rejected" or item.final is None:
        return
    data = Proposal.model_validate(item.final).model_dump(mode="json")
    if data["subject"] != item.entity_id:
        raise ReviewError(f"subject: must stay {item.entity_id!r}")
    concepts = [
        str(r[0])
        for r in await (
            await conn.execute(
                "WITH RECURSIVE under AS (SELECT concept_id FROM concept_nodes "
                "WHERE concept_id = %s UNION SELECT c.concept_id FROM concept_nodes c "
                "JOIN under u ON c.parent_id = u.concept_id) "
                "SELECT m.concept_id FROM node_manifest m JOIN under USING (concept_id) "
                "ORDER BY m.concept_id",
                (data["scope_id"],),
            )
        ).fetchall()
    ]
    if not concepts:
        raise ReviewError(f"scope_id: no locked concept at or under {data['scope_id']!r}")
    try:
        found = await gather(conn, data["scope_id"], concepts, item.entity_id)
    except LayerError as exc:
        raise ReviewError(str(exc)) from exc
    broken = [v.text() for v in covers(set(found.locked), set(found.used))(data)]
    if broken:
        raise ReviewError("; ".join(broken))
    version = found.version + 1
    await conn.execute(
        "INSERT INTO vocabulary_locks (subject, version, scope_id, concepts, aliases, item_id, "
        "approved_by) VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (
            item.entity_id,
            version,
            data["scope_id"],
            concepts,
            json.dumps(data["aliases"]),
            item.item_id,
            item.decided_by,
        ),
    )
    since = {
        str(r[0]): int(r[1])
        for r in await (
            await conn.execute(
                "SELECT token, added_in FROM trigger_vocabulary WHERE subject = %s "
                "AND version = %s",
                (item.entity_id, found.version),
            )
        ).fetchall()
    }
    rows = [(t, d, since[t]) for t, d in found.locked.items()]
    rows += [(a["token"], a["definition"], version) for a in data["additions"]]
    for token, definition, added_in in rows:
        await conn.execute(
            "INSERT INTO trigger_vocabulary (subject, version, token, definition, added_in) "
            "VALUES (%s, %s, %s, %s, %s)",
            (item.entity_id, version, token, definition, added_in),
        )
    alias = {a["from_token"]: a["to_token"] for a in data["aliases"]}
    if alias:
        templates = await (
            await conn.execute(
                "SELECT template_id, required_components FROM question_type_templates "
                "WHERE faculty_approved AND concept_id = ANY(%s)",
                (concepts,),
            )
        ).fetchall()
        for template, components in templates:
            mapped = list(dict.fromkeys(alias.get(c, c) for c in components or []))
            if mapped != list(components or []):
                await conn.execute(
                    "UPDATE question_type_templates SET required_components = %s "
                    "WHERE template_id = %s",
                    (json.dumps(mapped), template),
                )


VOCABULARY_KINDS = {KIND: ReviewKind(KIND, validate, apply)}
