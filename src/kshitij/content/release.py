"""Compile and release real diagnostic cards (baseline §15.5 B25; §6.5 C1, C3, C4; §8).

Decided with the owner on 11 Dec 2026 (baseline v0.40):

- **No model calls.** Every card is assembled from approved records: the option's approved
  diagnosis (`option_diagnoses`), the misconception (L5), its probe (L8), the concept's
  factsheet (L1) and its strongest prerequisite edges (L4).
- **One card per wrong option** of each matched MCQ, and **one concept fallback per numeric
  question** (C3), all checked against the card contract (`cards.parse_card`) before any is
  written. An MCQ whose options are not all approved yet is left out and listed.
- **A draft version** (`content_versions`) holds the cards; compiling again rebuilds the draft.
  One `content_release` review item shows what it holds. Approving it publishes the version,
  its questions and the concepts above them (students see only published rows, §8); the
  runtime serves it once an admin makes it live (B48, `content.live`).
- **What students read is written for them** (B48): "How to fix it" is the misconception's
  `remediation`, which faculty reword for the student through L5 `revise` before a release; a
  fallback card also carries the approved correct idea of each top misconception.
- **Probe options are shuffled** (B48), as the drafts put most right answers at B.
"""

import json
import random
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from kshitij.content.cards import garbled, parse_card
from kshitij.content.matching import SLIPS
from kshitij.content.provenance import card_inputs, compile_decision, probe_positions
from kshitij.layers.base import LayerError
from kshitij.llm.ledger import Pool, insert_decision
from kshitij.review.model import Conn, Draft, Item, ReviewError, ReviewKind
from kshitij.review.queue import ReviewQueue

KIND = "content_release"
ENTITY = "content_versions"
SEVERITY = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}
# Publish the concepts a version's cards sit on, and every concept above them: what students
# browse to reach the cards (§8: students read published concepts only).
PUBLISH_CONCEPTS = (
    "WITH RECURSIVE up AS (SELECT DISTINCT c.concept_id, c.parent_id FROM concept_nodes c "
    "JOIN diagnostic_cards d ON d.concept_id = c.concept_id WHERE d.content_version = %s "
    "UNION SELECT c.concept_id, c.parent_id FROM concept_nodes c "
    "JOIN up ON c.concept_id = up.parent_id) "
    "UPDATE concept_nodes SET status = 'published' WHERE concept_id IN (SELECT concept_id FROM up)"
)


# A probe whose wording depends on the order of its options keeps it.
ORDERED = re.compile(
    r"\b(?:(?:all|none|both|neither) of (?:the )?(?:above|these)"
    r"|(?:options?|both|neither) \(?(?-i:[A-D])\b)",
    re.IGNORECASE,
)


def shuffled(
    probe_id: int, prompt: str, options: list[dict[str, Any]], correct: str
) -> tuple[list[dict[str, str]], str]:
    """The probe's options in a mixed order, relabelled, and the right one's new label. The
    order depends on the probe alone, so compiling again gives the same card."""
    kept = [{"label": str(o["label"]), "text": str(o["text"])} for o in options]
    if any(ORDERED.search(t) for t in (prompt, *(o["text"] for o in kept))):
        return kept, correct
    mixed = random.Random(f"probe:{probe_id}").sample(kept, len(kept))  # noqa: S311 - not a secret
    labels = [o["label"] for o in kept]
    moved = {o["label"]: label for o, label in zip(mixed, labels, strict=True)}
    return [
        {"label": label, "text": o["text"]} for o, label in zip(mixed, labels, strict=True)
    ], moved[correct]


@dataclass(frozen=True)
class Built:
    question_id: str
    option_id: int | None
    card: dict[str, Any]
    probe_id: int | None
    misconception_id: str | None


class Concepts:
    """Per-concept reads, each done once per compile."""

    def __init__(self, conn: Conn, version_id: str) -> None:
        self.conn, self.version_id = conn, version_id
        self.cache: dict[tuple[str, str], Any] = {}

    async def _once(self, key: tuple[str, str], read: Callable[[], Awaitable[Any]]) -> Any:
        if key not in self.cache:
            self.cache[key] = await read()
        return self.cache[key]

    async def name(self, concept_id: str) -> str:
        async def read() -> str:
            row = await (
                await self.conn.execute(
                    "SELECT name FROM concept_nodes WHERE concept_id = %s", (concept_id,)
                )
            ).fetchone()
            return str(row[0]) if row else concept_id

        return str(await self._once(("name", concept_id), read))

    async def hints(self, concept_id: str) -> list[dict[str, str]]:
        """The two strongest locked prerequisites (L4), each with its reviewed rationale."""

        async def read() -> list[dict[str, str]]:
            rows = await (
                await self.conn.execute(
                    "SELECT e.from_concept_id, n.name, coalesce(e.rationale, e.reason, '') "
                    "FROM concept_edges e JOIN concept_nodes n "
                    "ON n.concept_id = e.from_concept_id WHERE e.to_concept_id = %s "
                    "AND e.edge_type = 'prerequisite' AND e.faculty_approved "
                    "ORDER BY e.blocking_weight DESC NULLS LAST, e.from_concept_id LIMIT 2",
                    (concept_id,),
                )
            ).fetchall()
            return [
                {"concept_id": str(r[0]), "name": str(r[1]), "why": str(r[2])}
                for r in rows
                if str(r[2]).strip()
            ]

        return list(await self._once(("hints", concept_id), read))

    async def misconceptions(self, concept_id: str) -> list[dict[str, Any]]:
        async def read() -> list[dict[str, Any]]:
            rows = await (
                await self.conn.execute(
                    "SELECT m.misconception_id, m.statement, m.why_held, "
                    "m.student_friendly_explanation, m.remediation, m.correct_conception, "
                    "m.severity, m.approved_by, m.approved_at FROM misconceptions m "
                    "JOIN misconception_concept_links l "
                    "USING (misconception_id) WHERE l.concept_id = %s AND m.faculty_approved "
                    "AND NOT m.fixture ORDER BY m.position",
                    (concept_id,),
                )
            ).fetchall()
            keys = ("misconception_id", "statement", "why_held", "explanation", "remediation",
                    "correct_idea", "severity", "approved_by", "approved_at")  # fmt: skip
            found = [dict(zip(keys, r, strict=True)) for r in rows]
            return sorted(found, key=lambda m: SEVERITY.get(str(m["severity"]), 9))

        return list(await self._once(("mis", concept_id), read))

    async def probe(self, misconception_id: str) -> dict[str, Any] | None:
        async def read() -> dict[str, Any] | None:
            row = await (
                await self.conn.execute(
                    "SELECT probe_id, diagnostic_probe, options, correct_label "
                    "FROM diagnostic_probes WHERE misconception_id = %s AND faculty_approved "
                    "AND NOT fixture AND options IS NOT NULL ORDER BY probe_id LIMIT 1",
                    (misconception_id,),
                )
            ).fetchone()
            if row is None:
                return None
            options, correct = shuffled(int(row[0]), str(row[1]), row[2], str(row[3]))
            return {"probe_id": int(row[0]), "misconception_id": misconception_id,
                    "prompt": row[1], "options": options, "correct_label": correct}  # fmt: skip

        found = await self._once(("probe", misconception_id), read)
        return dict(found) if found else None

    async def path(self, concept_id: str) -> tuple[list[str], str, Any]:
        """The approved solution path (L1), who approved it and when."""

        async def read() -> tuple[list[str], str, Any]:
            row = await (
                await self.conn.execute(
                    "SELECT solution_path_tree, approved_by, approved_at FROM concept_factsheets "
                    "WHERE concept_id = %s AND faculty_approved",
                    (concept_id,),
                )
            ).fetchone()
            if row is None:
                return [], "", None
            return [str(s["action"]) for s in row[0]][:8], str(row[1] or ""), row[2]

        found = await self._once(("path", concept_id), read)
        return list(found[0]), str(found[1]), found[2]

    def provenance(
        self, misconception_id: str | None, template: str | None, by: str, at: Any
    ) -> dict[str, Any]:
        return {
            "content_version": self.version_id,
            "fixture": False,
            "misconception_id": misconception_id,
            "distractor_template_id": template,
            "approved_by": by or "faculty",
            "approved_at": at.date() if at is not None else None,
        }

    async def fallback(self, concept_id: str, reason: str) -> tuple[dict[str, Any], int | None]:
        steps, by, at = await self.path(concept_id)
        if not steps:
            raise ReviewError(f"{concept_id} has no approved solution path for a fallback card")
        top = (await self.misconceptions(concept_id))[:3]
        probe = await self.probe(str(top[0]["misconception_id"])) if top else None
        card = {
            "card_type": "concept_fallback",
            "reason": reason,
            "solution_path": steps,
            "top_misconceptions": [
                {k: m[k] for k in ("misconception_id", "statement", "correct_idea")} for m in top
            ],
            "prereq_hints": await self.hints(concept_id),
            "probe": probe,
            "provenance": self.provenance(None, None, by, at),  # the L1 approval (v0.49)
        }
        return card, probe["probe_id"] if probe else None


QUESTIONS = (
    "SELECT question_id, primary_concept_id, question_type FROM questions "
    "WHERE primary_concept_id = ANY(%s) AND NOT fixture AND status IN ('approved', 'published') "
    "AND answer_status <> 'pending' ORDER BY primary_concept_id, paper_id, order_in_paper"
)


async def build(
    conn: Conn, version_id: str, concepts: list[str]
) -> tuple[list[Built], dict[str, Any]]:
    """Every card of the version, each checked against the contract, and what was left out."""
    reads = Concepts(conn, version_id)
    built: list[Built] = []
    unmatched: list[str] = []
    problems: list[str] = []
    for qid, cid, qtype in await (await conn.execute(QUESTIONS, (concepts,))).fetchall():
        common = {"concept_id": cid, "concept_name": await reads.name(cid)}
        try:
            if qtype != "MCQ":
                card, probe_id = await reads.fallback(cid, "numeric")
                built.append(Built(qid, None, {**common, **card}, probe_id, None))
                continue
            options = await (
                await conn.execute(
                    "SELECT o.option_id, o.option_label, d.kind, d.misconception_id, "
                    "d.distractor_template_id, d.slip_pattern, d.what_you_calculated, "
                    "d.what_happened, d.correct_step, d.approved_by, d.approved_at "
                    "FROM question_options o LEFT JOIN option_diagnoses d USING (option_id) "
                    "WHERE o.question_id = %s AND o.is_correct IS FALSE ORDER BY o.option_label",
                    (qid,),
                )
            ).fetchall()
            if not options or any(o[2] is None for o in options):
                unmatched.append(qid)
                continue
            for o in options:
                built.append(await _option_card(reads, qid, cid, common, o))
        except ReviewError as exc:
            problems.append(f"{qid}: {exc}")
    for b in built:
        problems += [
            f"{b.question_id}/{b.option_id}: {field} holds a broken math command"
            for field in garbled(b.card)
        ]
        try:
            parse_card(b.card)
        except ValidationError as exc:
            problems.append(f"{b.question_id}/{b.option_id}: {' '.join(str(exc).split())[:300]}")
    counts: dict[str, int] = {}
    for b in built:
        counts[b.card["card_type"]] = counts.get(b.card["card_type"], 0) + 1
    summary = {
        "questions": len({b.question_id for b in built}),
        "cards": len(built),
        "by_type": counts,
        "left_out_unmatched": unmatched,
        "problems": problems,
    }
    return built, summary


async def _option_card(
    reads: Concepts, qid: str, cid: str, common: dict[str, Any], o: Any
) -> Built:
    option_id, kind, mid, template, slip = int(o[0]), o[2], o[3], o[4], o[5]
    if kind == "misconception":
        m = next((x for x in await reads.misconceptions(cid) if x["misconception_id"] == mid), None)
        probe = await reads.probe(str(mid))
        if m is None or probe is None:
            raise ReviewError(f"{mid} has no approved {'probe' if m else 'misconception'} here")
        card = {
            "card_type": "misconception",
            "misconception_id": mid,
            "what_you_calculated": o[6],
            "why_it_felt_right": m["why_held"],
            "root_belief": m["explanation"],
            "how_to_fix": m["remediation"],
            "prereq_hints": await reads.hints(cid),
            "probe": probe,
            "provenance": reads.provenance(mid, template, o[9], o[10]),
        }
        return Built(qid, option_id, {**common, **card}, probe["probe_id"], mid)
    if kind == "execution_slip":
        card = {
            "card_type": "execution_slip",
            "slip_pattern": {"pattern_id": slip, "name": SLIPS.get(slip, slip)},
            "what_happened": o[7],
            "correct_step": o[8],
            "provenance": reads.provenance(None, None, o[9], o[10]),
        }
        return Built(qid, option_id, {**common, **card}, None, None)
    fallback, probe_id = await reads.fallback(cid, "unmapped_option")
    return Built(qid, option_id, {**common, **fallback}, probe_id, None)


class Releases:
    def __init__(self, pool: Pool, queue: ReviewQueue, scope: Any) -> None:
        self.pool, self.queue, self.scope = pool, queue, scope

    async def compile(self, scope_id: str, version_id: str, by: str) -> dict[str, Any]:
        """Rebuild the draft version's cards and stage one release item for it. A pending
        release item of the same version described the cards this replaces: it is withdrawn
        (rejected, code `other`, audited)."""
        subject, concepts = await self.scope(scope_id)
        async with self.pool.connection() as conn, conn.transaction():
            row = await (
                await conn.execute(
                    "SELECT state, fixture FROM content_versions WHERE version_id = %s FOR UPDATE",
                    (version_id,),
                )
            ).fetchone()
            if row is not None and (row[0] != "draft" or row[1]):
                raise LayerError(409, "version_frozen", f"{version_id} is {row[0]}; name a new one")
            built, summary = await build(conn, version_id, concepts)
            if summary["problems"] or not built:
                raise LayerError(
                    422, "cards_invalid",
                    "; ".join(summary["problems"][:20]) or f"no card to compile under {scope_id}",
                )  # fmt: skip
            await conn.execute(
                "INSERT INTO content_versions (version_id, label, fixture, created_by, scope_id) "
                "VALUES (%s, %s, false, %s, %s) ON CONFLICT (version_id) DO NOTHING",
                (version_id, f"{scope_id} cards", by, scope_id),
            )
            await conn.execute(
                "DELETE FROM diagnostic_cards WHERE content_version = %s", (version_id,)
            )
            positions = await probe_positions(
                conn, [b.probe_id for b in built if b.probe_id is not None]
            )
            for b in built:
                row = await (
                    await conn.execute(
                        "INSERT INTO diagnostic_cards (content_version, question_id, option_id, "
                        "card_type, concept_id, misconception_id, probe_id, card) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING card_id::text",
                        (version_id, b.question_id, b.option_id, b.card["card_type"],
                         b.card["concept_id"], b.misconception_id, b.probe_id,
                         json.dumps(b.card, default=str)),
                    )
                ).fetchone()  # fmt: skip
                if row is None:
                    raise RuntimeError("INSERT ... RETURNING returned no row")
                position = positions.get(b.probe_id) if b.probe_id is not None else None
                inputs = card_inputs(
                    version_id, b.question_id, b.option_id, b.card["card_type"],
                    b.card["concept_id"], position,
                )  # fmt: skip
                # Each card's sources, in the decision log (v0.48): explain starts here.
                await insert_decision(
                    conn, compile_decision(row[0], inputs, b.card["card_type"], by)
                )
            await conn.execute(
                "UPDATE content_versions SET summary = %s, scope_id = %s WHERE version_id = %s",
                (json.dumps(summary), scope_id, version_id),
            )
        async with self.pool.connection() as conn:
            stale = await (
                await conn.execute(
                    "SELECT item_id, version FROM review_items WHERE kind = %s "
                    "AND entity_id = %s AND state = 'pending'",
                    (KIND, version_id),
                )
            ).fetchall()
        for item_id, version in stale:
            await self.queue.act(
                item_id, "reject", by, version,
                reason=f"{version_id} was compiled again", reason_code="other",
            )  # fmt: skip
        samples: dict[str, Any] = {}
        for b in built:
            samples.setdefault(b.card["card_type"], json.loads(json.dumps(b.card, default=str)))
        payload = {"version_id": version_id, "scope_id": scope_id, "summary": summary,
                   "samples": list(samples.values())}  # fmt: skip
        item_id = await self.queue.submit(
            Draft(KIND, subject, ENTITY, version_id, payload, by, concept_id=scope_id)
        )
        return {**payload, "item_id": str(item_id)}


def validate(payload: dict[str, Any]) -> list[str]:
    found = [] if isinstance(payload.get("version_id"), str) else ["version_id: required"]
    if not isinstance(payload.get("summary"), dict):
        found.append("summary: required")
    return found


async def apply_release(conn: Conn, item: Item) -> None:
    """Approval publishes the version, its questions and the concepts students reach them by."""
    if item.state == "rejected" or item.final is None:
        return
    if item.final.get("version_id") != item.entity_id:
        raise ReviewError(f"version_id: must stay {item.entity_id!r}")
    row = await (
        await conn.execute(
            "SELECT state, scope_id FROM content_versions WHERE version_id = %s FOR UPDATE",
            (item.entity_id,),
        )
    ).fetchone()
    if row is None or row[0] != "draft":
        raise ReviewError(f"{item.entity_id} is not a draft version")
    count = await (
        await conn.execute(
            "SELECT count(*) FROM diagnostic_cards WHERE content_version = %s", (item.entity_id,)
        )
    ).fetchone()
    if not count or not count[0]:
        raise ReviewError(f"{item.entity_id} has no cards")
    await conn.execute(
        "UPDATE content_versions SET state = 'published', published_by = %s, published_at = now(), "
        "item_id = %s WHERE version_id = %s",
        (item.decided_by, item.item_id, item.entity_id),
    )
    await conn.execute(
        "UPDATE questions SET status = 'published', updated_at = now() WHERE question_id IN "
        "(SELECT question_id FROM diagnostic_cards WHERE content_version = %s)",
        (item.entity_id,),
    )
    await conn.execute(
        PUBLISH_CONCEPTS,
        (item.entity_id,),
    )


RELEASE_KINDS = {KIND: ReviewKind(KIND, validate, apply_release)}
