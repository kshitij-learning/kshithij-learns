"""The L5 bake-off and the golden set (baseline §15.5 B23; doc 99 §5; §6.6).

Decided with the owner on 10 Dec 2026 (baseline v0.38):

- **Both arms on the same concepts:** Gemini 3.8 Flash (`reason`) and Gemini 4 Argon
  (`author`) each build every concept's L5 once, with the same context and checks, a repair
  on its own tier and no escalation (escalating Flash to Argon would mix the arms). Nothing
  is written to the content tables; each arm's output is kept in `eval.l5_bakeoff`.
- **Blind review:** each arm that passed its checks is one `l5_bakeoff` item labelled A or B
  at random per concept; which model is behind a label is never shown. The reviewer
  approves, edits or rejects it as usual, and the decision becomes a verdict per record:
  kept unchanged is `accept`, kept changed is `edit`, removed is `reject`, and a record the
  reviewer adds is `added`.
- **The rule is fixed before the run** (`RULE`): Flash unless its accept rate (accepted plus
  edited records) is more than ten points below Argon's, or the confirmed recall shows a
  golden-set misconception Argon recovers and Flash misses.
- **No second generation:** the chosen arm's reviewed records are staged as ordinary
  `layer_l5` items, flagged with their bake-off verdicts.
- **Each model's own limit:** an arm waits for a slot on its own tier, sized from the route's
  `max_concurrent` (Argon allows 2), so the run never overfills a model's bulkhead. If any
  arm fails, the others are cancelled and the run is voided at once (11 Dec 2026, after the
  first live run overfilled Argon and left half a run behind).
- **Void:** a voided run's pending blind items are withdrawn (rejected by the voiding
  account, with an audit entry, code `other`) and it can never be scored, promoted or matched
  for recall.
- **Golden set:** the old bank is imported into `eval.legacy_bank` and never enters a
  prompt. Recall matches each old statement to each arm's statements by embedding; the
  reviewer confirms the matches in one `l5_recall` item.
"""

import asyncio
import csv
import datetime
import io
import json
import logging
import math
import secrets
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import Field

from kshitij.build.contract import Context, Contract, Target
from kshitij.build.loop import BY, BuildLoop
from kshitij.content.provenance import promote_decision
from kshitij.kernel.models import StrictModel
from kshitij.layers import l5
from kshitij.layers.specs import SPECS, LayerError, Prepared, flag
from kshitij.llm.embeddings import Embedder, EmbedText
from kshitij.llm.gateway import Gateway
from kshitij.llm.ledger import Pool, insert_decision
from kshitij.review.model import Conn, Draft, Item, ReviewError, ReviewKind
from kshitij.review.queue import ReviewQueue

log = logging.getLogger(__name__)

KIND = "l5_bakeoff"
RECALL_KIND = "l5_recall"
ENTITY = "l5_bakeoff"
RECALL_ENTITY = "l5_recall"
ARMS: tuple[Literal["reason", "author"], ...] = ("reason", "author")
MARGIN = 0.10
THRESHOLD = 0.80
MAX_LEGACY = 2000
RULE = (
    "Choose Gemini 3.8 Flash (reason) unless its accept rate (accepted plus edited records "
    "over records generated) is more than 10 points below Gemini 4 Argon's (author), or the "
    "confirmed recall shows a golden-set misconception Argon recovers and Flash misses; then "
    "choose Argon."
)
Tier = Literal["reason", "author"]


class BlindArm(StrictModel):
    """What the blind reviewer sees and may edit: one arm's misconceptions for one concept."""

    arm: Literal["A", "B"]
    concept_id: str = Field(min_length=1, max_length=120)
    misconceptions: list[l5.Misconception] = Field(min_length=1, max_length=l5.MAX_PER_CONCEPT)
    vocabulary_gaps: list[str] = Field(default_factory=list, max_length=6)


class Match(StrictModel):
    statement: str
    similarity: float


class RecallPair(StrictModel):
    legacy_id: str
    legacy: str
    reason: Match | None
    author: Match | None


class Recall(StrictModel):
    run_id: str
    threshold: float
    pairs: list[RecallPair] = Field(max_length=MAX_LEGACY)


def validate_arm(payload: dict[str, Any]) -> list[str]:
    try:
        data = BlindArm.model_validate(payload).model_dump(mode="json")
    except ValueError as exc:
        return [" ".join(str(exc).split())]
    return [v.text() for rule in l5.RULES for v in rule(data)]


def validate_recall(payload: dict[str, Any]) -> list[str]:
    try:
        Recall.model_validate(payload)
    except ValueError as exc:
        return [" ".join(str(exc).split())]
    return []


def verdicts(draft: list[dict[str, Any]], final: list[dict[str, Any]] | None) -> list[str]:
    """Each drafted record's verdict, then `added` for each record the reviewer wrote.

    An unchanged record is `accept`; a record whose statement survives in the final, however
    reworded (word overlap of at least a half), is `edit`; one with no counterpart is
    `reject`. A rejected item (`final` None) rejects every record."""
    if final is None:
        return ["reject"] * len(draft)
    left = list(range(len(final)))
    found: list[str] = []
    for m in draft:
        same = next((j for j in left if final[j] == m), None)
        if same is not None:
            left.remove(same)
            found.append("accept")
            continue
        scored = [(l5.overlap(m["statement"], final[j]["statement"]), j) for j in left]
        best = max(scored, default=(0.0, -1))
        if best[0] >= 0.5:
            left.remove(best[1])
            found.append("edit")
        else:
            found.append("reject")
    return found + ["added"] * len(left)


async def apply_arm(conn: Conn, item: Item) -> None:
    """The blind decision, as verdicts per record on the arm's row; nothing else is written."""
    row = await (
        await conn.execute("SELECT label FROM eval.l5_bakeoff WHERE item_id = %s", (item.item_id,))
    ).fetchone()
    if row is None:
        if item.state == "rejected":  # an arm staged just before its run was voided
            return
        raise ReviewError("this item is not part of a bake-off")
    final = None
    if item.state != "rejected" and item.final is not None:
        data = BlindArm.model_validate(item.final).model_dump(mode="json")
        if data["arm"] != row[0] or data["concept_id"] != item.draft["concept_id"]:
            raise ReviewError("arm and concept_id: must stay as drafted")
        final = data["misconceptions"]
    found = verdicts(item.draft["misconceptions"], final)
    await conn.execute(
        "UPDATE eval.l5_bakeoff SET verdicts = %s WHERE item_id = %s",
        (json.dumps(found), item.item_id),
    )


async def apply_recall(conn: Conn, item: Item) -> None:
    """The matches the reviewer kept are the confirmed recall."""
    if item.state == "rejected" or item.final is None:
        return
    data = Recall.model_validate(item.final).model_dump(mode="json")
    if data["run_id"] != item.entity_id:
        raise ReviewError(f"run_id: must stay {item.entity_id!r}")
    drafted = {p["legacy_id"] for p in item.draft["pairs"]}
    if {p["legacy_id"] for p in data["pairs"]} != drafted:
        raise ReviewError("pairs: keep every legacy record; clear a wrong match instead")
    confirmed = recall_of(data["pairs"])
    await conn.execute(
        "UPDATE eval.l5_recall SET confirmed = %s, item_id = %s, approved_by = %s, "
        "approved_at = now() WHERE run_id = %s",
        (json.dumps(confirmed), item.item_id, item.decided_by, item.entity_id),
    )


def recall_of(pairs: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(pairs)
    out: dict[str, Any] = {"legacy": total}
    for tier in ARMS:
        hit = sum(1 for p in pairs if p[tier] is not None)
        out[tier] = {"recovered": hit, "recall": round(hit / total, 3) if total else None}
    out["author_only"] = [p["legacy_id"] for p in pairs if p["author"] and not p["reason"]]
    out["reason_only"] = [p["legacy_id"] for p in pairs if p["reason"] and not p["author"]]
    return out


BAKEOFF_KINDS = {
    KIND: ReviewKind(KIND, validate_arm, apply_arm),
    RECALL_KIND: ReviewKind(RECALL_KIND, validate_recall, apply_recall),
}


class Capture:
    """Stands in for the review queue: the loop's draft is kept, not staged."""

    def __init__(self) -> None:
        self.draft: Draft | None = None

    async def pending(self, kind: str, entity_type: str, entity_id: str) -> bool:
        return False

    async def submit(self, draft: Draft) -> UUID:
        self.draft = draft
        return uuid4()


@dataclass(frozen=True)
class ArmRun:
    concept_id: str
    label: str
    tier: Tier
    status: str  # staged | human
    attempts: int
    cost_usd: Decimal
    item_id: UUID | None
    violations: list[str]


@dataclass(frozen=True)
class Bakeoff:
    run_id: str
    subject: str
    scope_id: str
    arms: list[ArmRun]

    @property
    def cost_usd(self) -> Decimal:
        return sum((a.cost_usd for a in self.arms), Decimal(0))


def score(rows: list[tuple[Any, ...]], confirmed: dict[str, Any] | None) -> dict[str, Any]:
    """Per arm: records generated and judged, the accept rate, the concepts whose output
    failed its checks; then the choice by RULE."""
    out: dict[str, Any] = {"rule": RULE}
    for tier in ARMS:
        mine = [r for r in rows if r[1] == tier]
        counted = {"accept": 0, "edit": 0, "reject": 0, "added": 0}
        for r in mine:
            for v in r[3] or []:
                counted[v] += 1
        generated = counted["accept"] + counted["edit"] + counted["reject"]
        out[tier] = {
            "concepts": len(mine),
            "failed_checks": sorted(r[0] for r in mine if r[2] == "human"),
            "records": generated,
            **counted,
            "accept_rate": round((counted["accept"] + counted["edit"]) / generated, 3)
            if generated
            else 0.0,
            "cost_usd": str(sum((Decimal(r[4]) for r in mine), Decimal(0))),
        }
    reasons = []
    if out["reason"]["accept_rate"] < out["author"]["accept_rate"] - MARGIN:
        reasons.append("Flash's accept rate is more than 10 points below Argon's")
    if confirmed and confirmed.get("author_only"):
        reasons.append(
            "Argon recovers golden-set misconceptions Flash misses: "
            + ", ".join(confirmed["author_only"])
        )
    out["recall"] = confirmed
    out["chosen_tier"] = "author" if reasons else "reason"
    out["why"] = "; ".join(reasons) or "Flash is not more than 10 points below Argon"
    return out


class BakeoffBuilder:
    def __init__(
        self, pool: Pool, gateway: Gateway, queue: ReviewQueue, embedder: Embedder, scope: Any
    ) -> None:
        self.pool, self.gateway, self.queue = pool, gateway, queue
        self.embedder, self.scope = embedder, scope

    async def start(self, scope_id: str, by: str, cap: Decimal | None = None) -> Bakeoff:
        spec = SPECS["L5"]
        subject, concepts = await self.scope(scope_id)
        async with self.pool.connection() as conn:
            ready = await (await conn.execute(SPECS["L9"].approved_sql, (concepts,))).fetchall()
        missing = sorted(set(concepts) - {str(r[0]) for r in ready})
        if missing:
            raise LayerError(409, "not_ready", f"L9 is not approved for: {', '.join(missing)}")
        stamp = f"{datetime.datetime.now(datetime.UTC):%Y%m%dT%H%M%S}"
        run_id = f"L5-{scope_id}-{stamp}"
        async with self.pool.connection() as conn:
            await conn.execute(
                "INSERT INTO eval.l5_bakeoff_runs (run_id, subject, scope_id, concepts, rule, "
                "started_by) VALUES (%s, %s, %s, %s, %s, %s)",
                (run_id, subject, scope_id, concepts, RULE, by),
            )
        log.info("bakeoff started", extra={"run_id": run_id, "concepts": len(concepts)})
        gates = {t: asyncio.Semaphore(self.gateway.routes[t].max_concurrent) for t in ARMS}

        async def arm(concept_id: str, prepared: Prepared, tier: Tier, label: str) -> ArmRun:
            async def read(_: Target) -> Context:
                return prepared.context

            contract = Contract(
                name=KIND,
                task=spec.kind,
                version="v1",
                tier=tier,
                schema=spec.schema,
                entity_type=ENTITY,
                review_kind=KIND,
                context=read,
                rules=prepared.rules,
                escalate_to=None,
                description=f"L5 bake-off arm {label}",
            )
            capture = Capture()
            loop = BuildLoop(self.gateway, self.gateway.ledger, capture)
            async with gates[tier]:
                outcome = await loop.run(contract, Target(concept_id, subject), run_id, cap)
            assert capture.draft is not None  # noqa: S101 - the loop always stages
            payload = capture.draft.payload
            broken = [v.text() for v in outcome.attempts[-1].violations]
            item_id = None
            if outcome.status == "staged":
                blind = {"arm": label, **payload}
                item_id = await self.queue.submit(
                    Draft(
                        kind=KIND,
                        subject=subject,
                        entity_type=ENTITY,
                        entity_id=f"{run_id}/{concept_id}/{label}",
                        payload=blind,
                        submitted_by=BY,
                        concept_id=concept_id,
                        source_ref=prepared.context.source_ref,
                        flags=prepared.flags,
                    )
                )
            async with self.pool.connection() as conn:
                await conn.execute(
                    "INSERT INTO eval.l5_bakeoff (run_id, concept_id, label, tier, status, "
                    "payload, violations, attempts, cost_usd, item_id) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (run_id, concept_id, label, tier, outcome.status, json.dumps(payload),
                     json.dumps(broken), len(outcome.attempts), outcome.cost_usd, item_id),
                )  # fmt: skip
            return ArmRun(concept_id, label, tier, outcome.status, len(outcome.attempts),
                          outcome.cost_usd, item_id, broken)  # fmt: skip

        async def concept(concept_id: str) -> list[ArmRun]:
            async with self.pool.connection() as conn:
                prepared = await spec.prepare(conn, concept_id)
            labels = ["A", "B"]
            if secrets.randbelow(2):
                labels.reverse()
            # A TaskGroup, not gather: if one arm fails, its sibling is cancelled before the run
            # is voided, so no blind item is staged after the void (CI caught it, 11 Dec).
            async with asyncio.TaskGroup() as arms:
                started = [arms.create_task(arm(concept_id, prepared, t, lab))
                           for t, lab in zip(ARMS, labels, strict=True)]  # fmt: skip
            return [t.result() for t in started]

        try:
            async with asyncio.TaskGroup() as group:
                tasks = [group.create_task(concept(c)) for c in concepts]
        except BaseExceptionGroup as failed:
            first: BaseException = failed
            while isinstance(first, BaseExceptionGroup):  # the arm's own error, not a wrapper
                first = first.exceptions[0]
            await self.void(run_id, by, f"an arm failed: {type(first).__name__}: {first}"[:300])
            if isinstance(first, Exception):
                raise first from failed
            raise
        found = [t.result() for t in tasks]
        return Bakeoff(run_id, subject, scope_id, [a for arms in found for a in arms])

    async def _run(self, conn: Conn, run_id: str) -> tuple[Any, ...]:
        run = await (
            await conn.execute(
                "SELECT subject, scope_id, concepts, chosen_tier, scored, promoted_at, "
                "voided_at, void_reason FROM eval.l5_bakeoff_runs WHERE run_id = %s",
                (run_id,),
            )
        ).fetchone()
        if run is None:
            raise LayerError(404, "not_found", f"no bake-off {run_id!r}")
        return tuple(run)

    async def _open(self, conn: Conn, run_id: str) -> tuple[Any, ...]:
        """The run, refused if it was voided."""
        run = await self._run(conn, run_id)
        if run[6] is not None:
            raise LayerError(409, "voided", f"{run_id} was voided: {run[7]}")
        return run

    async def runs(self, scope_id: str) -> list[dict[str, Any]]:
        """Every bake-off over a scope, newest first, without the models' names."""
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT run_id, created_at, scored IS NOT NULL, promoted_at IS NOT NULL, "
                    "voided_at IS NOT NULL, void_reason FROM eval.l5_bakeoff_runs "
                    "WHERE scope_id = %s ORDER BY created_at DESC, run_id DESC",
                    (scope_id,),
                )
            ).fetchall()
        return [
            {"run_id": r[0], "created_at": r[1], "scored": r[2], "promoted": r[3],
             "voided": r[4], "void_reason": r[5]}
            for r in rows
        ]  # fmt: skip

    async def void(self, run_id: str, by: str, reason: str) -> dict[str, Any]:
        """Mark the run void and withdraw its pending blind items (rejected by `by`, code
        `other`, through the review queue so the audit trail and decision log record it)."""
        async with self.pool.connection() as conn:
            run = await self._run(conn, run_id)
            if run[5] is not None:
                raise LayerError(409, "promoted", f"{run_id} was promoted; it cannot be voided")
            if run[6] is None:
                await conn.execute(
                    "UPDATE eval.l5_bakeoff_runs SET voided_at = now(), voided_by = %s, "
                    "void_reason = %s WHERE run_id = %s",
                    (by, reason, run_id),
                )
            pending = await (
                await conn.execute(
                    "SELECT item_id, version FROM review_items WHERE kind = %s AND state = "
                    "'pending' AND starts_with(entity_id, %s) ORDER BY entity_id",
                    (KIND, f"{run_id}/"),
                )
            ).fetchall()
        withdrawn = []
        for item_id, version in pending:
            await self.queue.act(
                item_id, "reject", by, version,
                reason=f"bake-off {run_id} voided: {reason}", reason_code="other",
            )  # fmt: skip
            withdrawn.append(str(item_id))
        log.warning("bakeoff voided", extra={"run_id": run_id, "withdrawn": len(withdrawn)})
        return {"run_id": run_id, "voided": True, "reason": run[7] or reason,
                "withdrawn": withdrawn}  # fmt: skip

    async def read(self, run_id: str) -> dict[str, Any]:
        """Progress while the blind review is open (no tier shown); the report once scored."""
        async with self.pool.connection() as conn:
            run = await self._run(conn, run_id)
            rows = await (
                await conn.execute(
                    "SELECT concept_id, label, status, verdicts IS NOT NULL, item_id "
                    "FROM eval.l5_bakeoff WHERE run_id = %s ORDER BY concept_id, label",
                    (run_id,),
                )
            ).fetchall()
            recall = await (
                await conn.execute(
                    "SELECT measured, confirmed FROM eval.l5_recall WHERE run_id = %s", (run_id,)
                )
            ).fetchone()
        to_judge = [r for r in rows if r[2] == "staged"]
        return {
            "run_id": run_id,
            "subject": run[0],
            "scope_id": run[1],
            "rule": RULE,
            "items": [
                {"concept_id": r[0], "label": r[1], "status": r[2], "judged": r[3], "item_id": r[4]}
                for r in rows
            ],
            "judged": sum(1 for r in to_judge if r[3]),
            "to_judge": len(to_judge),
            "scored": run[4],
            "promoted": run[5] is not None,
            "voided": run[6] is not None,
            "void_reason": run[7],
            "recall": {"measured": recall[0], "confirmed": recall[1]} if recall else None,
        }

    async def score(self, run_id: str) -> dict[str, Any]:
        async with self.pool.connection() as conn:
            await self._open(conn, run_id)
            rows = await (
                await conn.execute(
                    "SELECT concept_id, tier, status, verdicts, cost_usd FROM eval.l5_bakeoff "
                    "WHERE run_id = %s",
                    (run_id,),
                )
            ).fetchall()
            waiting = [r[0] for r in rows if r[2] == "staged" and r[3] is None]
            if waiting:
                raise LayerError(
                    409,
                    "not_judged",
                    f"{len(waiting)} blind item(s) still wait for review",
                )
            recall = await (
                await conn.execute(
                    "SELECT confirmed FROM eval.l5_recall WHERE run_id = %s", (run_id,)
                )
            ).fetchone()
            report = score([tuple(r) for r in rows], recall[0] if recall else None)
            await conn.execute(
                "UPDATE eval.l5_bakeoff_runs SET scored = %s, chosen_tier = %s WHERE run_id = %s",
                (json.dumps(report), report["chosen_tier"], run_id),
            )
        return report

    async def promote(self, run_id: str) -> dict[str, Any]:
        """Stage the chosen arm's reviewed records as `layer_l5` items, without a model call.
        A concept whose chosen arm failed its checks or was rejected outright is left for a
        normal `layer L5` run."""
        async with self.pool.connection() as conn:
            run = await self._open(conn, run_id)
            if run[3] is None:
                raise LayerError(409, "not_scored", "score the bake-off first")
            if run[5] is not None:
                raise LayerError(409, "promoted", f"{run_id} was promoted already")
            rows = await (
                await conn.execute(
                    "SELECT b.concept_id, b.status, b.verdicts, r.state, r.final, b.label "
                    "FROM eval.l5_bakeoff b LEFT JOIN review_items r USING (item_id) "
                    "WHERE b.run_id = %s AND b.tier = %s ORDER BY b.concept_id",
                    (run_id, run[3]),
                )
            ).fetchall()
        staged, left = [], []
        arms: dict[str, str] = {}
        for concept_id, status, judged, state, final, label in rows:
            if status != "staged" or state == "rejected" or final is None:
                left.append(concept_id)
                continue
            if await self.queue.pending(l5.KIND, l5.ENTITY, concept_id):
                left.append(concept_id)
                continue
            payload = {k: v for k, v in final.items() if k != "arm"}
            counts = {v: judged.count(v) for v in ("accept", "edit", "reject", "added")}
            note = flag(
                "bakeoff",
                f"from bake-off {run_id} ({run[3]}), reviewed blind: "
                + ", ".join(f"{n} {v}" for v, n in counts.items() if n),
            )
            item = await self.queue.submit(
                Draft(
                    kind=l5.KIND,
                    subject=run[0],
                    entity_type=l5.ENTITY,
                    entity_id=concept_id,
                    payload=payload,
                    submitted_by=BY,
                    layer=l5.LAYER,
                    scope_type="node",
                    scope_id=concept_id,
                    concept_id=concept_id,
                    flags=(note,),
                )
            )
            staged.append({"concept_id": concept_id, "item_id": str(item)})
            arms[concept_id] = str(label)
        async with self.pool.connection() as conn, conn.transaction():
            await conn.execute(
                "UPDATE eval.l5_bakeoff_runs SET promoted_at = now() WHERE run_id = %s",
                (run_id,),
            )
            # Which arm each concept's misconceptions came from, so explain reaches the
            # calls that wrote them (they are charged to the arm, v0.48).
            for concept_id, label in arms.items():
                await insert_decision(conn, promote_decision(run_id, concept_id, label, run[3]))
        return {"run_id": run_id, "tier": run[3], "staged": staged, "left": left}

    async def recall(self, run_id: str, threshold: float = THRESHOLD) -> dict[str, Any]:
        """Match every golden-set record in the run's scope to each arm's statements by
        embedding, and stage the matches for the reviewer to confirm."""
        async with self.pool.connection() as conn:
            run = await self._open(conn, run_id)
            legacy = await (
                await conn.execute(
                    "SELECT legacy_id, statement FROM eval.legacy_bank WHERE subject = %s "
                    "AND scope_id = %s ORDER BY legacy_id",
                    (run[0], run[1]),
                )
            ).fetchall()
            arms = await (
                await conn.execute(
                    "SELECT tier, payload FROM eval.l5_bakeoff WHERE run_id = %s", (run_id,)
                )
            ).fetchall()
        if not legacy:
            raise LayerError(409, "no_golden_set", f"no old-bank record is loaded for {run[1]}")
        statements: dict[str, list[str]] = {t: [] for t in ARMS}
        for tier, payload in arms:
            for m in payload.get("misconceptions", []) if isinstance(payload, dict) else []:
                if isinstance(m, dict) and isinstance(m.get("statement"), str):
                    statements[str(tier)].append(m["statement"])
        texts = [str(r[1]) for r in legacy] + [s for t in ARMS for s in statements[t]]
        vectors = await self.embedder.embed_many(
            [EmbedText(t, "SEMANTIC_SIMILARITY", entity_type=ENTITY, entity_id=run_id)
             for t in dict.fromkeys(texts)],
            run_id=run_id,
        )  # fmt: skip
        by_text = dict(zip(dict.fromkeys(texts), (v.values for v in vectors), strict=True))
        pairs = []
        for legacy_id, statement in legacy:
            pair: dict[str, Any] = {"legacy_id": legacy_id, "legacy": statement}
            for tier in ARMS:
                best = max(
                    ((cosine(by_text[statement], by_text[s]), s) for s in statements[tier]),
                    default=(0.0, ""),
                )
                pair[tier] = (
                    {"statement": best[1], "similarity": round(best[0], 3)}
                    if best[0] >= threshold
                    else None
                )
            pairs.append(pair)
        measured = {"threshold": threshold, **recall_of(pairs)}
        payload = {"run_id": run_id, "threshold": threshold, "pairs": pairs}
        async with self.pool.connection() as conn:
            await conn.execute(
                "INSERT INTO eval.l5_recall (run_id, threshold, measured) VALUES (%s, %s, %s) "
                "ON CONFLICT (run_id) DO UPDATE SET threshold = excluded.threshold, "
                "measured = excluded.measured, confirmed = NULL, item_id = NULL, "
                "approved_by = NULL, approved_at = NULL",
                (run_id, threshold, json.dumps(measured)),
            )
        item = None
        if not await self.queue.pending(RECALL_KIND, RECALL_ENTITY, run_id):
            item = await self.queue.submit(
                Draft(
                    kind=RECALL_KIND,
                    subject=run[0],
                    entity_type=RECALL_ENTITY,
                    entity_id=run_id,
                    payload=payload,
                    submitted_by=BY,
                )
            )
        return {"run_id": run_id, "measured": measured, "item_id": item}

    async def load_legacy(
        self, subject: str, scope_id: str, source: str, data: bytes, by: str
    ) -> dict[str, Any]:
        """The old bank as CSV (legacy_id, statement; optional old_node, correct_conception,
        faculty_approved), loaded as it is. A record already loaded is kept; a different
        record under the same id is refused."""
        rows = parse_legacy(data)
        added = same = 0
        async with self.pool.connection() as conn, conn.transaction():
            for r in rows:
                old = await (
                    await conn.execute(
                        "SELECT subject, scope_id, statement FROM eval.legacy_bank "
                        "WHERE legacy_id = %s",
                        (r["legacy_id"],),
                    )
                ).fetchone()
                if old is not None:
                    if tuple(old) != (subject, scope_id, r["statement"]):
                        raise LayerError(
                            409,
                            "conflict",
                            f"{r['legacy_id']} is loaded already with other content",
                        )
                    same += 1
                    continue
                await conn.execute(
                    "INSERT INTO eval.legacy_bank (legacy_id, subject, scope_id, old_node, "
                    "statement, correct_conception, faculty_approved, source_file, loaded_by) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (r["legacy_id"], subject, scope_id, r["old_node"], r["statement"],
                     r["correct_conception"], r["faculty_approved"], source, by),
                )  # fmt: skip
                added += 1
        return {"scope_id": scope_id, "added": added, "already_loaded": same}


def parse_legacy(data: bytes) -> list[dict[str, Any]]:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise LayerError(422, "invalid_file", "the file is not UTF-8 CSV") from exc
    reader = csv.DictReader(io.StringIO(text))
    fields = {f.strip() for f in reader.fieldnames or []}
    if not {"legacy_id", "statement"} <= fields:
        raise LayerError(422, "invalid_file", "the CSV needs legacy_id and statement columns")
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for n, raw in enumerate(reader, 2):
        r = {k.strip(): (v or "").strip() for k, v in raw.items() if k}
        if not r.get("legacy_id") or not r.get("statement"):
            raise LayerError(422, "invalid_file", f"line {n}: legacy_id and statement are required")
        if r["legacy_id"] in seen:
            raise LayerError(422, "invalid_file", f"line {n}: {r['legacy_id']} repeats")
        seen.add(r["legacy_id"])
        approved = r.get("faculty_approved", "").lower()
        if approved not in ("", "true", "false", "yes", "no"):
            raise LayerError(
                422, "invalid_file", f"line {n}: faculty_approved is true, false or blank"
            )
        rows.append(
            {
                "legacy_id": r["legacy_id"],
                "statement": r["statement"],
                "old_node": r.get("old_node") or None,
                "correct_conception": r.get("correct_conception") or None,
                "faculty_approved": None if not approved else approved in ("true", "yes"),
            }
        )
    if not rows:
        raise LayerError(422, "invalid_file", "the CSV has no records")
    if len(rows) > MAX_LEGACY:
        raise LayerError(422, "invalid_file", f"at most {MAX_LEGACY} records per file")
    return rows


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0
