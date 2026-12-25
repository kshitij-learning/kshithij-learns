"""How far each chapter's build has got (baseline §15.5 B47), read for the Studio's Chapters
tab: every concept's layers, the vocabulary, the option matches, the releases and what each
step has cost. Read only, no model call; the steps are the existing routes.

What may run next is read from the same places the steps check: a layer's `after` and
`approved_sql` (`layers.specs`), the vocabulary's own `gather`, the matcher's questions. So a
step shown as `ready` is one its route accepts.
"""

import re
from decimal import Decimal
from typing import Any

from kshitij.content import live, matching, release
from kshitij.layers import vocabulary
from kshitij.layers.specs import SPECS, LayerError
from kshitij.layers.specs import vocabulary as locked_vocabulary
from kshitij.llm.ledger import Pool
from kshitij.review.model import Conn

# Build order (§6.1). The vocabulary comes between L9 and L5.
ORDER = ("L1", "L2", "L3", "L4", "L9", "L5", "L6", "L8", "L1B")

# Keyed past questions by primary concept: what a chapter can be tested on.
COUNTS = (
    "SELECT primary_concept_id, count(*) FILTER (WHERE answer_status <> 'pending' "
    "AND question_type = 'MCQ'), count(*) FILTER (WHERE answer_status <> 'pending' "
    "AND question_type <> 'MCQ'), count(*) FILTER (WHERE answer_status = 'pending') "
    "FROM questions WHERE NOT fixture AND status IN ('approved', 'published') "
    "AND primary_concept_id = ANY(%s) GROUP BY 1"
)
# A step's calls carry its run id: layer:<L>:<scope>:<stamp>, vocabulary:<subject>:<scope>,
# match:<scope>:<stamp>, and L5-<scope>-<stamp> for a bake-off, which is counted as L5.
SPENT = (
    "SELECT step, sum(cost_usd) FROM (SELECT cost_usd, CASE split_part(run_id, ':', 1) "
    "WHEN 'layer' THEN split_part(run_id, ':', 2) WHEN 'vocabulary' THEN 'vocabulary' "
    "WHEN 'match' THEN 'match' ELSE 'L5' END AS step, CASE split_part(run_id, ':', 1) "
    "WHEN 'match' THEN split_part(run_id, ':', 2) "
    "WHEN 'layer' THEN split_part(run_id, ':', 3) "
    "WHEN 'vocabulary' THEN split_part(run_id, ':', 3) "
    "ELSE substring(run_id from '^L5-(.+)-[0-9]{8}T[0-9]{6}') END AS scope "
    "FROM llm_calls WHERE run_id IS NOT NULL) c WHERE scope = ANY(%s) GROUP BY 1"
)  # fmt: skip


async def approved(conn: Conn, concepts: list[str]) -> dict[str, set[str]]:
    """The approved concepts of every layer."""
    out = {}
    for layer in ORDER:
        rows = await (await conn.execute(SPECS[layer].approved_sql, (concepts,))).fetchall()
        out[layer] = {str(r[0]) for r in rows}
    return out


async def latest_items(conn: Conn, kinds: list[str], ids: list[str]) -> dict[Any, tuple[Any, str]]:
    """The newest review item of each (kind, entity): its id and state."""
    rows = await (
        await conn.execute(
            "SELECT DISTINCT ON (kind, entity_id) kind, entity_id, item_id, state "
            "FROM review_items WHERE kind = ANY(%s) AND entity_id = ANY(%s) "
            "ORDER BY kind, entity_id, created_at DESC",
            (kinds, ids),
        )
    ).fetchall()
    return {(str(r[0]), str(r[1])): (r[2], str(r[3])) for r in rows}


def cell(item: tuple[Any, str] | None, done: bool, ready: bool) -> dict[str, Any]:
    """One thing's state in one step. `rejected` marks a ready one whose last draft faculty
    rejected: it must be run `fresh`, or the cached draft comes back (v0.43)."""
    waiting = item is not None and item[1] == "pending"
    state = "pending" if waiting else "approved" if done else "ready" if ready else "blocked"
    return {
        "state": state,
        "item_id": item[0] if item is not None and waiting else None,
        "rejected": state == "ready" and item is not None and item[1] == "rejected",
    }


def version_name(chapter_id: str, versions: list[dict[str, Any]], taken: list[str]) -> str:
    """The version a compile should build: the chapter's open draft, else the next number."""
    draft = next((v for v in versions if v["state"] == "draft"), None)
    if draft is not None:
        return str(draft["version_id"])
    stem = re.sub(r"[^a-z0-9_-]", "-", chapter_id.lower())
    numbers = [int(m[1]) for t in taken if (m := re.fullmatch(re.escape(stem) + r"-v(\d+)", t))]
    return f"{stem}-v{max(numbers, default=0) + 1}"


class Chapters:
    def __init__(self, pool: Pool, scope: Any, served: live.LiveVersions) -> None:
        self.pool, self.scope, self.served = pool, scope, served

    async def listing(self) -> list[dict[str, Any]]:
        """Every chapter of a locked subject, the most past questions first."""
        async with self.pool.connection() as conn:
            nodes = await (
                await conn.execute(
                    "SELECT m.chapter, coalesce(c.name, m.chapter), m.subject, "
                    "array_agg(m.concept_id) FROM node_manifest m "
                    "JOIN manifest_locks l ON l.subject = m.subject "
                    "JOIN concept_nodes c ON c.concept_id = m.chapter "
                    "WHERE NOT c.fixture GROUP BY 1, 2, 3"
                )
            ).fetchall()
            concepts = [str(c) for r in nodes for c in r[3]]
            counts = {
                str(r[0]): r[1:] for r in await (await conn.execute(COUNTS, (concepts,))).fetchall()
            }
            done = await approved(conn, concepts)
            serving = (await live.read(conn, self.served.pinned)).by_chapter
            versions = await self._versions(conn, [str(r[0]) for r in nodes], serving)
        out = []
        for chapter, name, subject, own in nodes:
            keyed = [counts.get(c, (0, 0, 0)) for c in own]
            latest = versions.get(str(chapter), [])
            out.append(
                {
                    "chapter_id": chapter,
                    "name": name,
                    "subject": subject,
                    "concepts": len(own),
                    "questions": sum(n[0] + n[1] for n in keyed),
                    "awaiting_key": sum(n[2] for n in keyed),
                    "layers_approved": sum(len(done[layer] & set(own)) for layer in ORDER),
                    "layers_total": len(ORDER) * len(own),
                    "release": latest[0] if latest else None,
                    "live_version": serving.get(str(chapter)),
                }
            )
        return sorted(out, key=lambda c: (-c["questions"], c["name"]))

    async def read(self, chapter_id: str) -> dict[str, Any]:
        subject, concepts = await self.scope(chapter_id)
        async with self.pool.connection() as conn:
            names = {
                str(r[0]): str(r[1])
                for r in await (
                    await conn.execute(
                        "SELECT concept_id, name FROM concept_nodes WHERE concept_id = ANY(%s)",
                        ([chapter_id, *concepts],),
                    )
                ).fetchall()
            }
            counts = {
                str(r[0]): r[1:] for r in await (await conn.execute(COUNTS, (concepts,))).fetchall()
            }
            done = await approved(conn, concepts)
            items = await latest_items(conn, [SPECS[x].kind for x in ORDER], concepts)
            version, _ = await locked_vocabulary(conn, subject)
            words = await self._vocabulary(conn, chapter_id, concepts, subject)
            questions = await self._questions(conn, concepts, done["L6"])
            serving = (await live.read(conn, self.served.pinned)).by_chapter
            versions = (await self._versions(conn, [chapter_id], serving)).get(chapter_id, [])
            changes = await live.history(conn, chapter_id)
            taken = await (await conn.execute("SELECT version_id FROM content_versions")).fetchall()
            under = await (
                await conn.execute(
                    "WITH RECURSIVE under AS (SELECT concept_id FROM concept_nodes "
                    "WHERE concept_id = %s UNION SELECT c.concept_id FROM concept_nodes c "
                    "JOIN under u ON c.parent_id = u.concept_id) SELECT concept_id FROM under",
                    (chapter_id,),
                )
            ).fetchall()
            spent = await (await conn.execute(SPENT, ([str(r[0]) for r in under],))).fetchall()
        rows = []
        for c in concepts:
            mcq, numeric, awaiting = counts.get(c, (0, 0, 0))
            layers = {}
            for layer in ORDER:
                spec = SPECS[layer]
                ready = spec.after is None or c in done[spec.after]
                ready = ready and (layer != "L5" or version > 0)  # L5 needs a locked vocabulary
                layers[layer] = cell(items.get((spec.kind, c)), c in done[layer], ready)
            rows.append(
                {"concept_id": c, "name": names[c], "mcq": mcq, "numeric": numeric,
                 "awaiting_key": awaiting, "layers": layers}
            )  # fmt: skip
        return {
            "chapter_id": chapter_id,
            "name": names[chapter_id],
            "subject": subject,
            "concepts": rows,
            "vocabulary": words,
            "questions": questions,
            "releases": versions,
            "live_version": serving.get(chapter_id),
            "live_history": changes,
            "next_version": version_name(chapter_id, versions, [str(r[0]) for r in taken]),
            "spent": {str(r[0]): Decimal(r[1]) for r in spent},
        }

    async def _vocabulary(
        self, conn: Conn, chapter_id: str, concepts: list[str], subject: str
    ) -> dict[str, Any]:
        """Whether the chapter's templates use tokens outside the subject's lock. A token an
        earlier version merged into another is not new: the draft using it needs an edit."""
        waiting = await (
            await conn.execute(
                "SELECT item_id FROM review_items WHERE kind = %s AND entity_id = %s "
                "AND state = 'pending' ORDER BY created_at DESC LIMIT 1",
                (vocabulary.KIND, subject),
            )
        ).fetchone()
        out: dict[str, Any] = {"new_tokens": [], "merged": [],
                               "item_id": waiting[0] if waiting else None}  # fmt: skip
        try:
            found = await vocabulary.gather(conn, chapter_id, concepts, subject)
        except LayerError:  # a concept has no templates to read yet
            return {**out, "state": "pending" if waiting else "blocked"}
        aliases = {
            str(a["from_token"]): str(a["to_token"])
            for r in await (
                await conn.execute(
                    "SELECT aliases FROM vocabulary_locks WHERE subject = %s ORDER BY version",
                    (subject,),
                )
            ).fetchall()
            for a in r[0]
        }
        outside = sorted(t for t in found.used if t not in found.locked)
        out["new_tokens"] = [t for t in outside if t not in aliases]
        out["merged"] = [{"token": t, "use": aliases[t]} for t in outside if t in aliases]
        state = "pending" if waiting else "ready" if out["new_tokens"] else "approved"
        return {**out, "state": state}

    async def _questions(
        self, conn: Conn, concepts: list[str], ready: set[str]
    ) -> list[dict[str, Any]]:
        rows = await (await conn.execute(matching.QUESTIONS, (concepts,))).fetchall()
        ids = [str(r[0]) for r in rows]
        done = {
            str(r[0])
            for r in await (
                await conn.execute(
                    "SELECT DISTINCT question_id FROM option_diagnoses WHERE question_id = ANY(%s)",
                    (ids,),
                )
            ).fetchall()
        }
        items = await latest_items(conn, [matching.KIND], ids)
        return [
            {"question_id": q, "concept_id": str(c),
             **cell(items.get((matching.KIND, q)), q in done, str(c) in ready)}
            for q, c in ((str(r[0]), r[1]) for r in rows)
        ]  # fmt: skip

    async def _versions(
        self, conn: Conn, chapters: list[str], serving: dict[str, str]
    ) -> dict[str, list[dict[str, Any]]]:
        """Each chapter's releases, newest first."""
        rows = await (
            await conn.execute(
                "SELECT v.scope_id, v.version_id, v.state, v.summary, v.published_by, "
                "v.published_at, (SELECT i.item_id FROM review_items i WHERE i.kind = %s "
                "AND i.entity_id = v.version_id AND i.state = 'pending' LIMIT 1) "
                "FROM content_versions v WHERE NOT v.fixture AND v.scope_id = ANY(%s) "
                "ORDER BY v.created_at DESC, v.version_id DESC",
                (release.KIND, chapters),
            )
        ).fetchall()
        out: dict[str, list[dict[str, Any]]] = {}
        for scope, version, state, summary, by, at, item in rows:
            held = summary or {}
            out.setdefault(str(scope), []).append(
                {
                    "version_id": version,
                    "state": state,
                    "questions": held.get("questions", 0),
                    "cards": held.get("cards", 0),
                    "left_out": held.get("left_out_unmatched", []),
                    "item_id": item,
                    "published_by": by,
                    "published_at": at,
                    "served": version == serving.get(str(scope)),
                }
            )
        return out
