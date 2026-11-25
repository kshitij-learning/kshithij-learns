"""Embeddings and vector search over HTTP (baseline §12; B05): POST /v1/embeddings,
POST /v1/embeddings/backfill, POST /v1/search/concepts, POST /v1/search/questions.
Studio-internal; ops and admin only until services call them with their own identities."""

from decimal import Decimal
from typing import Annotated, Self

from fastapi import APIRouter, Depends, Request
from pydantic import Field, model_validator

from kshitij.kernel.auth import Principal, require_roles
from kshitij.kernel.errors import ApiError
from kshitij.kernel.models import StrictModel, Usd
from kshitij.llm.api import to_api_error
from kshitij.llm.embeddings import Embedder, EmbedText
from kshitij.llm.types import (
    EmbeddingInvalid,
    LlmError,
    NotEmbedded,
    TaskType,
    UnknownEntity,
)
from kshitij.llm.vectors import MAX_BACKFILL, MAX_RESULTS, Kind, VectorStore
from kshitij.resilience import BulkheadFull, CircuitOpen, TimedOut

router = APIRouter(prefix="/v1", tags=["embeddings"])
Ops = Annotated[Principal, Depends(require_roles("ops", "admin"))]
MAX_TEXTS = 100
MAX_CHARS = 20_000  # far above any question; the 2,048-token limit is enforced by Vertex


def _error(exc: Exception) -> ApiError:
    if isinstance(exc, EmbeddingInvalid):
        return ApiError(422, "invalid_embedding", str(exc))
    if isinstance(exc, UnknownEntity):
        return ApiError(404, "not_found", str(exc))
    if isinstance(exc, NotEmbedded):
        return ApiError(409, "not_embedded", str(exc))
    return to_api_error(exc)


FAILURES = (LlmError, CircuitOpen, BulkheadFull, TimedOut)


class TextIn(StrictModel):
    text: str = Field(min_length=1, max_length=MAX_CHARS)
    title: str | None = Field(default=None, max_length=500)


class EmbedRequestIn(StrictModel):
    task_type: TaskType
    texts: list[TextIn] = Field(min_length=1, max_length=MAX_TEXTS)


class EmbeddingOut(StrictModel):
    values: list[float]
    cached: bool
    cost_usd: Usd


class EmbedResponseOut(StrictModel):
    model: str
    dimensions: int
    task_type: TaskType
    cost_usd: Usd
    embeddings: list[EmbeddingOut]


@router.post("/embeddings", response_model=EmbedResponseOut)
async def embed(body: EmbedRequestIn, request: Request, _: Ops) -> EmbedResponseOut:
    """Unit-length vectors for up to 100 texts; all or nothing."""
    embedder: Embedder = request.app.state.embedder
    items = [EmbedText(t.text, body.task_type, t.title) for t in body.texts]
    try:
        done = await embedder.embed_many(items)
    except FAILURES as exc:
        raise _error(exc) from exc
    return EmbedResponseOut(
        model=embedder.model,
        dimensions=embedder.dimensions,
        task_type=body.task_type,
        cost_usd=sum((e.cost_usd for e in done), Decimal(0)),
        embeddings=[
            EmbeddingOut(values=e.values, cached=e.cached, cost_usd=e.cost_usd) for e in done
        ],
    )


class BackfillIn(StrictModel):
    kind: Kind
    ids: list[str] | None = Field(default=None, min_length=1, max_length=MAX_BACKFILL)
    run_id: str | None = None


class BackfillOut(StrictModel):
    kind: Kind
    embedded: int
    up_to_date: int
    remaining: int
    cost_usd: Usd


@router.post("/embeddings/backfill", response_model=BackfillOut)
async def backfill(body: BackfillIn, request: Request, _: Ops) -> BackfillOut:
    """Embed concepts or questions whose vector is missing or stale (B05 decision 4)."""
    store: VectorStore = request.app.state.vectors
    try:
        done = await store.backfill(body.kind, body.ids, body.run_id)
    except FAILURES as exc:
        raise _error(exc) from exc
    return BackfillOut(**done.__dict__)


class ConceptSearchIn(StrictModel):
    query: str = Field(min_length=1, max_length=MAX_CHARS)
    k: int = Field(default=10, ge=1, le=MAX_RESULTS)
    subject: str | None = None
    level: int | None = Field(default=None, ge=1, le=5)


class ConceptHitOut(StrictModel):
    concept_id: str
    name: str
    subject: str
    level: int
    similarity: float


class ConceptSearchOut(StrictModel):
    model: str
    results: list[ConceptHitOut]


@router.post("/search/concepts", response_model=ConceptSearchOut)
async def search_concepts(body: ConceptSearchIn, request: Request, _: Ops) -> ConceptSearchOut:
    """Concepts closest to a phrase or question, most similar first."""
    store: VectorStore = request.app.state.vectors
    try:
        hits, _embedding = await store.search_concepts(body.query, body.k, body.subject, body.level)
    except FAILURES as exc:
        raise _error(exc) from exc
    return ConceptSearchOut(
        model=store.embedder.model, results=[ConceptHitOut(**h.__dict__) for h in hits]
    )


class QuestionSearchIn(StrictModel):
    query: str | None = Field(default=None, min_length=1, max_length=MAX_CHARS)
    question_id: str | None = None
    k: int = Field(default=10, ge=1, le=MAX_RESULTS)
    subject: str | None = None

    @model_validator(mode="after")
    def _one_source(self) -> Self:
        if (self.query is None) == (self.question_id is None):
            raise ValueError("give exactly one of query or question_id")
        return self


class QuestionHitOut(StrictModel):
    question_id: str
    subject: str
    question_text: str
    similarity: float


class QuestionSearchOut(StrictModel):
    model: str
    results: list[QuestionHitOut]


@router.post("/search/questions", response_model=QuestionSearchOut)
async def search_questions(body: QuestionSearchIn, request: Request, _: Ops) -> QuestionSearchOut:
    """Questions most like a text, or like a stored question (excluding itself)."""
    store: VectorStore = request.app.state.vectors
    try:
        hits, _embedding = await store.search_questions(
            body.k, body.query, body.question_id, body.subject
        )
    except FAILURES as exc:
        raise _error(exc) from exc
    return QuestionSearchOut(
        model=store.embedder.model, results=[QuestionHitOut(**h.__dict__) for h in hits]
    )
