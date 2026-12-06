"""Embed and dedupe approved questions (baseline §15.5 B14; doc 05 S5; baseline M2).

Exact duplicates share a normalised-text hash: the question and its options with LaTeX
spacing commands, `$` delimiters, whitespace and case taken out, options in sorted order (the
same question with shuffled options is still the same question). Near duplicates are
questions whose B05 vectors (SEMANTIC_SIMILARITY) are at least `threshold` alike. Both are
flagged in `question_duplicates` for faculty and never merged.

The threshold is calibrated, not guessed: `calibrate` embeds pairs known to be the same
question (one question read twice by transcription, from `source.transcriptions`) and pairs
known to differ (other questions of the same paper and subject), and reports where they
separate.
"""

import hashlib
import itertools
import random
import re
from dataclasses import dataclass, field
from decimal import Decimal

from kshitij.llm.embeddings import EmbedText
from kshitij.llm.ledger import Pool
from kshitij.llm.vectors import QUESTION_TASK, VectorStore
from kshitij.review.model import Conn

THRESHOLD = 0.95  # until calibration (B14 exit) replaces it; see the baseline's v0.30 row
NEIGHBOURS = 5
SPACING = re.compile(r"\\[,;:! ]|\\q?quad|\\(?:left|right)(?![a-zA-Z])|\$|\s+")


def normalise(text: str) -> str:
    return SPACING.sub("", text).lower()


def text_hash(question_text: str, options: list[str]) -> str:
    parts = [normalise(question_text), *sorted(normalise(o) for o in options)]
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


@dataclass
class DedupeRun:
    questions: int = 0  # approved questions considered
    hashed: int = 0
    embedded: int = 0
    cost_usd: Decimal = Decimal(0)
    exact: list[tuple[str, str]] = field(default_factory=list)
    near: list[tuple[str, str, float]] = field(default_factory=list)
    threshold: float = THRESHOLD


@dataclass
class Calibration:
    same: list[float]  # similarities of pairs that are one question read twice
    different: list[float]  # of pairs of different questions
    suggested: float | None  # midway between the closest pair of each kind, if they separate
    cost_usd: Decimal


class Dedupe:
    def __init__(self, pool: Pool, vectors: VectorStore) -> None:
        self.pool = pool
        self.vectors = vectors

    async def run(self, paper_id: str | None = None, threshold: float = THRESHOLD) -> DedupeRun:
        """Hash and embed the approved questions (of one paper, or all), then flag exact and
        near duplicates against every approved question. Re-runs add nothing twice."""
        out = DedupeRun(threshold=threshold)
        ids = await self._hash(paper_id, out)
        out.questions = len(ids)
        if not ids:
            return out
        filled = await self.vectors.backfill("questions", ids, f"dedupe:{paper_id or 'all'}")
        out.embedded, out.cost_usd = filled.embedded, filled.cost_usd
        await self._exact(ids, out)
        await self._near(ids, out)
        return out

    async def _hash(self, paper_id: str | None, out: DedupeRun) -> list[str]:
        async with self.pool.connection() as conn, conn.transaction():
            rows = await (
                await conn.execute(
                    "SELECT q.question_id, q.question_text, q.text_hash, "
                    "coalesce(array_agg(o.option_text ORDER BY o.position) "
                    "FILTER (WHERE o.option_text IS NOT NULL), '{}') "
                    "FROM questions q LEFT JOIN question_options o USING (question_id) "
                    "WHERE NOT q.fixture AND q.status <> 'draft' "
                    "AND (%(p)s::text IS NULL OR q.paper_id = %(p)s) "
                    "GROUP BY q.question_id ORDER BY q.question_id",
                    {"p": paper_id},
                )
            ).fetchall()
            for qid, text, old, options in rows:
                new = text_hash(str(text), [str(o) for o in options])
                if new != old:
                    out.hashed += 1
                    await conn.execute(
                        "UPDATE questions SET text_hash = %s WHERE question_id = %s", (new, qid)
                    )
        return [str(r[0]) for r in rows if str(r[1]).strip()]

    async def _exact(self, ids: list[str], out: DedupeRun) -> None:
        async with self.pool.connection() as conn, conn.transaction():
            rows = await (
                await conn.execute(
                    "SELECT a.question_id, b.question_id FROM questions a JOIN questions b "
                    "ON b.text_hash = a.text_hash AND b.question_id < a.question_id "
                    "WHERE a.question_id = ANY(%s) AND NOT b.fixture ORDER BY 1, 2",
                    (ids,),
                )
            ).fetchall()
            for a, b in rows:
                if await _flag(conn, a, b, "exact", 1.0, out.threshold):
                    out.exact.append((a, b))

    async def _near(self, ids: list[str], out: DedupeRun) -> None:
        """Each question's nearest approved neighbours; a pair at or over the threshold is
        flagged once, newer id against older, unless it is already an exact pair."""
        for qid in ids:
            hits, _ = await self.vectors.search_questions(k=NEIGHBOURS, question_id=qid)
            async with self.pool.connection() as conn, conn.transaction():
                for hit in hits:
                    if hit.similarity < out.threshold:
                        continue
                    a, b = max(qid, hit.question_id), min(qid, hit.question_id)
                    if await _flag(conn, a, b, "near", hit.similarity, out.threshold):
                        out.near.append((a, b, round(hit.similarity, 4)))

    async def calibrate(self, paper_ids: list[str], seed: int = 7) -> Calibration:
        """Similarity of one question read twice (every pair of distinct transcriptions of
        the same question) against pairs of different questions of the same subject (as
        many, sampled with `seed`)."""
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT DISTINCT t.paper_id, t.subject, (q ->> 'question_number')::int, "
                    "q ->> 'question_text' FROM source.transcriptions t, "
                    "jsonb_array_elements(t.output -> 'questions') q "
                    "WHERE t.paper_id = ANY(%s) AND coalesce(q ->> 'question_text', '') <> '' "
                    "ORDER BY 1, 2, 3, 4",
                    (paper_ids,),
                )
            ).fetchall()
        texts: dict[tuple[str, str, int], list[str]] = {}
        for paper, subject, number, text in rows:
            texts.setdefault((str(paper), str(subject), int(number)), []).append(str(text))
        same = [p for versions in texts.values() for p in itertools.combinations(versions, 2)]
        firsts = [(k, v[0]) for k, v in sorted(texts.items())]
        others = [
            (a[1], b[1])
            for a, b in itertools.combinations(firsts, 2)
            if a[0][:2] == b[0][:2]  # same paper and subject
        ]
        sampler = random.Random(seed)  # noqa: S311 - a reproducible sample, not a secret
        different = sampler.sample(others, min(len(others), max(len(same), 20)))
        similar_same, cost_a = await self._similarities(same)
        similar_diff, cost_b = await self._similarities(different)
        suggested = None
        if similar_same and similar_diff and min(similar_same) > max(similar_diff):
            suggested = round((min(similar_same) + max(similar_diff)) / 2, 4)
        return Calibration(sorted(similar_same), sorted(similar_diff), suggested, cost_a + cost_b)

    async def _similarities(self, pairs: list[tuple[str, str]]) -> tuple[list[float], Decimal]:
        unique = sorted({t for pair in pairs for t in pair})
        if not unique:
            return [], Decimal(0)
        embedder = self.vectors.embedder
        found = await embedder.embed_many([EmbedText(t, QUESTION_TASK) for t in unique])
        vector = {t: e.values for t, e in zip(unique, found, strict=True)}
        cost = sum((e.cost_usd for e in found), Decimal(0))
        return [
            round(sum(x * y for x, y in zip(vector[a], vector[b], strict=True)), 4)
            for a, b in pairs
        ], cost


async def _flag(conn: Conn, a: str, b: str, kind: str, similarity: float, threshold: float) -> bool:
    row = await (
        await conn.execute(
            "INSERT INTO question_duplicates (question_id, duplicate_of, kind, similarity, "
            "threshold) VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING 1",
            (a, b, kind, similarity, threshold),
        )
    ).fetchone()
    return row is not None
