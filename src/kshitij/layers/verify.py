"""The independent key check for L8 probes (baseline §6.4; B24).

A probe's stated key is never trusted to the model that wrote it. Before an L8 item is
staged, a solver on the reason tier (Gemini 3.8 Flash) with Gemini's code-execution tool works
each probe out:

- **The 30-second probe** is sent without its key; the solver returns the label it computes.
  A different label is a `key_mismatch`.
- **The practice problem** is sent with its stated answer, which the solver compares with its
  own result after computing it (equivalence of two maths expressions needs judgement, so this
  half is weaker); a disagreement is a `practice_mismatch`.
- A solver that cannot decide, or a failed call, is `key_unverified`: never a pass.

Every check is kept in `probe_key_checks` so the catch rate can be reported, and approval of
an item refuses a flagged probe that faculty left unchanged (`specs.apply_l8`). Code execution
with JSON output was confirmed on gemini-3.8-flash in Vertex `global` on 11 Dec 2026.
"""

import asyncio
import dataclasses
import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import Field

from kshitij.build.contract import Violation
from kshitij.kernel.models import StrictModel
from kshitij.layers import l8
from kshitij.llm.gateway import Call, Gateway
from kshitij.llm.types import BudgetExceeded, LlmError
from kshitij.review.model import Conn, Draft
from kshitij.review.queue import ReviewQueue

TASK = "layer_l8_verify"
TIER: Literal["reason"] = "reason"
TOOLS = ("code_execution",)
Verdict = Literal["agrees", "differs", "unsure"]


class Solved(StrictModel):
    diagnostic_label: Literal["A", "B", "C", "D", "none"] = Field(
        description="the option your computation gives; none if no option matches"
    )
    practice_result: str = Field(min_length=1, max_length=200)
    practice_verdict: Verdict = Field(description="is the stated practice answer the same?")
    work: str = Field(min_length=1, max_length=2000)


def flag(code: str, message: str) -> dict[str, Any]:
    return {"code": code, "field": "$", "message": message}


@dataclass(frozen=True)
class Check:
    position: int
    part: Literal["diagnostic", "practice"]
    stated: str
    solved: str | None
    agrees: bool | None
    call_id: UUID | None


class Verifier:
    """Shared by every run, so the solver never holds more calls than its tier allows."""

    def __init__(self, gateway: Gateway) -> None:
        self.gateway = gateway
        self.gate = asyncio.Semaphore(gateway.routes[TIER].max_concurrent)

    async def solve(
        self, concept_id: str, position: int, probe: dict[str, Any], run_id: str,
        cap: Decimal | None,
    ) -> list[Check]:  # fmt: skip
        options = "\n".join(f"({o['label']}) {o['text']}" for o in probe["options"])
        call = Call(
            task=TASK,
            version="v1",
            tier=TIER,
            variables={
                "stem": probe["stem"],
                "options": options,
                "practice": probe["practice_problem"],
                "stated": probe["practice_answer"],
            },
            schema=Solved,
            run_id=run_id,
            run_cap_usd=cap,
            entity_type=l8.ENTITY,
            entity_id=f"{concept_id}#{position}",
            builtin_tools=TOOLS,
            wait_for_slot=True,
            timeout_seconds=150.0,  # a code-execution solve can run long (v0.41)
        )
        try:
            async with self.gate:
                result = await self.gateway.generate(call)
        except BudgetExceeded:
            raise
        except LlmError as exc:
            call_id = exc.call_id if isinstance(exc.call_id, UUID) else None
            return [
                Check(position, "diagnostic", probe["correct_label"], None, None, call_id),
                Check(position, "practice", probe["practice_answer"], None, None, call_id),
            ]
        solved = Solved.model_validate(result.data)
        label = None if solved.diagnostic_label == "none" else solved.diagnostic_label
        verdict = {"agrees": True, "differs": False, "unsure": None}[solved.practice_verdict]
        call_id = result.call_id if isinstance(result.call_id, UUID) else None
        return [
            Check(position, "diagnostic", probe["correct_label"], label,
                  None if label is None else label == probe["correct_label"], call_id),
            Check(position, "practice", probe["practice_answer"], solved.practice_result,
                  verdict, call_id),
        ]  # fmt: skip

    async def check(
        self, concept_id: str, payload: dict[str, Any], run_id: str, cap: Decimal | None
    ) -> list[Check]:
        async with asyncio.TaskGroup() as group:  # a budget stop cancels the other solves
            tasks = [group.create_task(self.solve(concept_id, i, p, run_id, cap))
                     for i, p in enumerate(payload["probes"])]  # fmt: skip
        return [c for t in tasks for c in t.result()]


def flags_of(checks: list[Check], misconceptions: list[str]) -> tuple[dict[str, Any], ...]:
    out = []
    for c in checks:
        who = f"probes[{c.position}] ({misconceptions[c.position]})"
        if c.agrees is None:
            out.append(flag("key_unverified", f"{who} {c.part}: the solver could not decide; "
                                              "check the key by hand"))  # fmt: skip
        elif not c.agrees and c.part == "diagnostic":
            out.append(flag("key_mismatch", f"{who}: the key says {c.stated}, an independent "
                                            f"solve gives {c.solved}"))  # fmt: skip
        elif not c.agrees:
            out.append(flag("practice_mismatch", f"{who} practice: the answer says "
                                                 f"{c.stated!r}, an independent solve gives "
                                                 f"{c.solved!r}"))  # fmt: skip
    return tuple(out)


class Checking:
    """Stands in for the review queue inside the build loop for L8: solves every probe of the
    draft before staging it, flags any disagreement, and keeps the checks."""

    def __init__(
        self,
        queue: ReviewQueue,
        verifier: Verifier,
        pool: Any,
        flags: tuple[dict[str, Any], ...],
        run_id: str,
        cap: Decimal | None,
        concept_id: str = "",
    ) -> None:
        self.queue, self.verifier, self.pool = queue, verifier, pool
        self.concept_id = concept_id
        self.flags, self.run_id, self.cap = flags, run_id, cap
        self.found: tuple[dict[str, Any], ...] = ()  # what the solver flagged, for the run
        self.solved: tuple[str, list[Check]] | None = None  # the last verified payload

    async def verify(self, payload: dict[str, Any]) -> list[Violation]:
        """The build loop's check (v0.42): solve every probe of an attempt that passed the
        rules; each disagreement is a violation, so the loop repairs it and escalates before
        staging. The checks are kept, so staging that same payload does not solve it again."""
        probes = l8.Probes.model_validate(payload).model_dump(mode="json")["probes"]
        checks = await self.verifier.check(self.concept_id, {"probes": probes}, self.run_id,
                                           self.cap)  # fmt: skip
        self.solved = (_key(probes), checks)
        found = flags_of(checks, [p["misconception_id"] for p in probes])
        return [Violation(f["code"], f["field"], f["message"]) for f in found]

    async def pending(self, kind: str, entity_type: str, entity_id: str) -> bool:
        return await self.queue.pending(kind, entity_type, entity_id)

    async def submit(self, draft: Draft) -> UUID:
        try:  # a draft that never passed its rules goes to faculty as it is, unsolved
            probes = l8.Probes.model_validate(draft.payload).model_dump(mode="json")["probes"]
        except ValueError:
            probes = []
        reused = self.solved is not None and probes and self.solved[0] == _key(probes)
        if reused:  # verified in the loop: its flags are already the draft's (its violations)
            assert self.solved is not None  # noqa: S101 - narrowed above
            checks = self.solved[1]
        else:
            checks = await self.verifier.check(draft.entity_id, {"probes": probes}, self.run_id,
                                               self.cap) if probes else []  # fmt: skip
        self.found = flags_of(checks, [p["misconception_id"] for p in probes])
        extra = () if reused else self.found
        item_id = await self.queue.submit(
            dataclasses.replace(draft, flags=draft.flags + self.flags + extra)
        )
        async with self.pool.connection() as conn:
            await record(conn, item_id, draft.entity_id, checks)
        return item_id


async def record(conn: Conn, item_id: UUID, concept_id: str, checks: list[Check]) -> None:
    for c in checks:
        await conn.execute(
            "INSERT INTO probe_key_checks (item_id, concept_id, position, part, stated, solved, "
            "agrees, call_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (item_id, concept_id, c.position, c.part, c.stated, c.solved, c.agrees, c.call_id),
        )


async def blocked(conn: Conn, item_id: UUID, draft: dict[str, Any],
                  final: dict[str, Any]) -> list[str]:  # fmt: skip
    """Probes whose independent solve disagreed and that faculty approved unchanged."""
    rows = await (
        await conn.execute(
            "SELECT position, part, stated, solved FROM probe_key_checks WHERE item_id = %s "
            "AND agrees = false ORDER BY position, part",
            (item_id,),
        )
    ).fetchall()
    before, after = draft.get("probes", []), final.get("probes", [])
    found = []
    for position, part, stated, solved in rows:
        i = int(position)
        if i < len(before) and i < len(after) and before[i] == after[i]:
            found.append(
                f"probes[{i}] {part}: the key says {stated!r} but an independent solve gives "
                f"{solved!r}; change the probe or its key, or reject the item"
            )
    return found


def _key(probes: list[dict[str, Any]]) -> str:
    return json.dumps(probes, sort_keys=True)


def _probe(payload: Any, position: int) -> str | None:
    probes = payload.get("probes", []) if isinstance(payload, dict) else []
    return json.dumps(probes[position], sort_keys=True) if position < len(probes) else None


async def report(conn: Conn, concepts: list[str]) -> dict[str, Any]:
    """The catch rate (B24 exit): checks made, how many disagreed, and what faculty did with
    the disagreeing probes once decided."""
    rows = await (
        await conn.execute(
            "SELECT c.part, c.agrees, c.position, r.state, r.draft, r.final "
            "FROM probe_key_checks c JOIN review_items r USING (item_id) "
            "WHERE c.concept_id = ANY(%s)",
            (concepts,),
        )
    ).fetchall()
    out: dict[str, Any] = {}
    for part in ("diagnostic", "practice"):
        mine = [r for r in rows if r[0] == part]
        flagged = [r for r in mine if r[1] is False]
        decided = [r for r in flagged if r[3] != "pending"]
        changed = [r for r in decided if r[3] == "rejected" or _probe(r[4], r[2]) != _probe(
            r[5], r[2])]  # fmt: skip
        out[part] = {
            "checked": len(mine),
            "agreed": sum(1 for r in mine if r[1] is True),
            "disagreed": len(flagged),
            "unverified": sum(1 for r in mine if r[1] is None),
            "disagreed_decided": len(decided),
            "faculty_changed_or_rejected": len(changed),
        }
    return out
