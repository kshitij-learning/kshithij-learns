"""Concept and question vectors in pgvector (baseline §11 `embedding_meta`; B05).

What each table stores (B05 decision 1):
- concept_nodes.embedding: RETRIEVAL_DOCUMENT of the concept's path, titled with its name;
  searched with a RETRIEVAL_QUERY embedding of the question or phrase (Concept Mapper
  signal 2).
- questions.question_embedding: SEMANTIC_SIMILARITY of the question text, compared with
  other questions (dedupe in B14, similar questions).

Search compares only vectors stamped with the current model and size, so a re-embedding
with another model can never mix with the old vectors. Backfill writes all vectors of one
call in one transaction, or none.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from kshitij.llm.embeddings import Embedder, Embedding, EmbedText, as_pgvector, text_sha256
from kshitij.llm.ledger import Pool
from kshitij.llm.types import NotEmbedded, TaskType, UnknownEntity

Kind = Literal["concepts", "questions"]
MAX_RESULTS = 50
MAX_BACKFILL = 2000
CONCEPT_TASK: TaskType = "RETRIEVAL_DOCUMENT"
QUESTION_TASK: TaskType = "SEMANTIC_SIMILARITY"


@dataclass(frozen=True)
class ConceptHit:
    concept_id: str
    name: str
    subject: str
    level: int
    similarity: float


@dataclass(frozen=True)
class QuestionHit:
    question_id: str
    subject: str
    question_text: str
    similarity: float


@dataclass(frozen=True)
class Backfill:
    kind: Kind
    embedded: int
    up_to_date: int
    remaining: int  # still stale after this call's cap; call again
    cost_usd: Decimal


# Each concept with the names on its path from the subject down, e.g.
# "Mathematics > Functions > Domain and range".
CONCEPT_TEXTS = """
WITH RECURSIVE path AS (
  SELECT concept_id, parent_id, name, subject, name AS trail, 0 AS depth
  FROM concept_nodes WHERE {where}
  UNION ALL
  SELECT path.concept_id, parent.parent_id, path.name, path.subject,
         parent.name || ' > ' || path.trail, path.depth + 1
  FROM path JOIN concept_nodes parent ON parent.concept_id = path.parent_id
  WHERE path.depth < 10
)
SELECT DISTINCT ON (p.concept_id) p.concept_id, p.name, p.subject, p.trail,
       c.embedding_model, c.embedding_dim, c.embedding_text_sha256
FROM path p JOIN concept_nodes c USING (concept_id)
ORDER BY p.concept_id, p.depth DESC
"""


def concept_text(subject: str, trail: str) -> str:
    return f"{subject}: {trail}"


class VectorStore:
    def __init__(self, embedder: Embedder, pool: Pool) -> None:
        self.embedder = embedder
        self.pool = pool

    # --- search ------------------------------------------------------------------------

    async def search_concepts(
        self, query: str, k: int = 10, subject: str | None = None, level: int | None = None
    ) -> tuple[list[ConceptHit], Embedding]:
        embedding = await self.embedder.embed(EmbedText(query, "RETRIEVAL_QUERY"))
        vector = as_pgvector(embedding.values)
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT concept_id, name, subject, level, 1 - (embedding <=> %(v)s::vector) "
                    "FROM concept_nodes WHERE NOT fixture AND embedding_model = %(model)s "
                    "AND embedding_dim = %(dim)s "
                    "AND (%(subject)s::text IS NULL OR subject = %(subject)s) "
                    "AND (%(level)s::int IS NULL OR level = %(level)s) "
                    "ORDER BY embedding <=> %(v)s::vector, concept_id LIMIT %(k)s",
                    self._params(vector, k, subject=subject, level=level),
                )
            ).fetchall()
        return [ConceptHit(r[0], r[1], r[2], r[3], float(r[4])) for r in rows], embedding

    async def search_questions(
        self,
        k: int = 10,
        query: str | None = None,
        question_id: str | None = None,
        subject: str | None = None,
    ) -> tuple[list[QuestionHit], Embedding | None]:
        """Questions most like a text, or like a stored question (which is left out)."""
        embedding = None
        if question_id is not None:
            vector = await self._stored_question_vector(question_id)
        else:
            embedding = await self.embedder.embed(EmbedText(query or "", QUESTION_TASK))
            vector = as_pgvector(embedding.values)
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT question_id, subject, question_text, "
                    "1 - (question_embedding <=> %(v)s::vector) FROM questions "
                    "WHERE NOT fixture AND embedding_model = %(model)s "
                    "AND embedding_dim = %(dim)s "
                    "AND (%(subject)s::text IS NULL OR subject = %(subject)s) "
                    "AND question_id IS DISTINCT FROM %(exclude)s "
                    "ORDER BY question_embedding <=> %(v)s::vector, question_id LIMIT %(k)s",
                    self._params(vector, k, subject=subject, exclude=question_id),
                )
            ).fetchall()
        return [QuestionHit(r[0], r[1], r[2], float(r[3])) for r in rows], embedding

    def _params(self, vector: str, k: int, **filters: object) -> dict[str, object]:
        return {
            "v": vector,
            "model": self.embedder.model,
            "dim": self.embedder.dimensions,
            "k": max(1, min(k, MAX_RESULTS)),
            "level": None,
            **filters,
        }

    async def _stored_question_vector(self, question_id: str) -> str:
        async with self.pool.connection() as conn:
            row = await (
                await conn.execute(
                    "SELECT question_embedding::text, embedding_model, embedding_dim "
                    "FROM questions WHERE question_id = %s",
                    (question_id,),
                )
            ).fetchone()
        if row is None:
            raise UnknownEntity(f"no question {question_id}")
        if row[0] is None or (row[1], row[2]) != (self.embedder.model, self.embedder.dimensions):
            raise NotEmbedded(f"question {question_id} has no {self.embedder.model} vector yet")
        return str(row[0])

    # --- backfill ----------------------------------------------------------------------

    async def backfill(
        self, kind: Kind, ids: list[str] | None = None, run_id: str | None = None
    ) -> Backfill:
        """Embed rows whose vector is missing, from another model or size, or from older
        text. With ids, only those rows (unknown ids are an error); without, every row."""
        if ids is not None and not ids:
            raise UnknownEntity("no ids given")
        if ids is not None and len(ids) > MAX_BACKFILL:
            raise UnknownEntity(f"at most {MAX_BACKFILL} ids per backfill")
        candidates = await (self._concepts(ids) if kind == "concepts" else self._questions(ids))
        if ids is not None:
            missing = sorted(set(ids) - {c[0] for c in candidates})
            if missing:
                raise UnknownEntity(f"unknown {kind}: {', '.join(missing[:10])}")
        stale_all = [c for c in candidates if c[2] != self._stamp(c[1].text)]
        stale = stale_all[:MAX_BACKFILL]
        embeddings = await self.embedder.embed_many([c[1] for c in stale], run_id)
        table, column, key = (
            ("concept_nodes", "embedding", "concept_id")
            if kind == "concepts"
            else ("questions", "question_embedding", "question_id")
        )
        async with self.pool.connection() as conn, conn.transaction():
            for (row_id, _, _), embedding in zip(stale, embeddings, strict=True):
                await conn.execute(
                    f"UPDATE {table} SET {column} = %s::vector, embedding_model = %s, "  # noqa: S608 - fixed names
                    "embedding_dim = %s, embedding_task = %s, embedding_text_sha256 = %s, "
                    f"embedded_at = now() WHERE {key} = %s",
                    (
                        as_pgvector(embedding.values),
                        embedding.model,
                        embedding.dimensions,
                        embedding.task_type,
                        embedding.text_sha256,
                        row_id,
                    ),
                )
        cost = sum((e.cost_usd for e in embeddings), Decimal(0))
        return Backfill(
            kind,
            len(stale),
            len(candidates) - len(stale_all),
            len(stale_all) - len(stale),
            cost,
        )

    def _stamp(self, text: str) -> tuple[str, int, str]:
        return (self.embedder.model, self.embedder.dimensions, text_sha256(text))

    async def _concepts(
        self, ids: list[str] | None
    ) -> list[tuple[str, EmbedText, tuple[str, int, str] | None]]:
        # Fixture concepts are never embedded or searched (B29 decision 1).
        where = "NOT fixture AND " + ("concept_id = ANY(%(ids)s)" if ids is not None else "true")
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(CONCEPT_TEXTS.format(where=where), {"ids": ids})
            ).fetchall()
        return [
            (
                r[0],
                EmbedText(concept_text(r[2], r[3]), CONCEPT_TASK, r[1], "concept", r[0]),
                (r[4], r[5], r[6]) if r[4] is not None else None,
            )
            for r in rows
        ]

    async def _questions(
        self, ids: list[str] | None
    ) -> list[tuple[str, EmbedText, tuple[str, int, str] | None]]:
        async with self.pool.connection() as conn:
            rows = await (
                await conn.execute(
                    "SELECT question_id, question_text, embedding_model, embedding_dim, "
                    "embedding_text_sha256 FROM questions WHERE NOT fixture "
                    "AND (%(ids)s::text[] IS NULL OR question_id = ANY(%(ids)s)) "
                    "ORDER BY question_id",
                    {"ids": ids},
                )
            ).fetchall()
        return [
            (
                r[0],
                EmbedText(r[1], QUESTION_TASK, None, "question", r[0]),
                (r[2], r[3], r[4]) if r[2] is not None else None,
            )
            for r in rows
        ]
