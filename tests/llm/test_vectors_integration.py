"""Vectors in pgvector (B05): backfill with model stamps, staleness, all-or-nothing writes,
search ordering and filters, and the HTTP endpoints."""

import datetime
import math
from collections.abc import AsyncIterator
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg_pool import AsyncConnectionPool

from kshitij.db import migrate
from kshitij.llm.embeddings import Embedder
from kshitij.llm.fake import FakeProvider
from kshitij.llm.gateway import Gateway
from kshitij.llm.ledger import Ledger, Pool
from kshitij.llm.routing import load_embedding_route, load_routing
from kshitij.llm.types import EmbedRequest, EmbedResponse, NotEmbedded, ProviderError, UnknownEntity
from kshitij.llm.vectors import VectorStore, concept_text
from kshitij.main import create_app
from tests.kernel.conftest import make_settings
from tools import dev_token

# Words that steer the scripted vectors: each owns one axis, so similarity is predictable.
AXES = ["domain", "range", "newton", "force", "equilibrium", "acid"]


def keyword_vector(request: EmbedRequest) -> EmbedResponse:
    text = request.text.lower()
    values = [0.0] * request.dimensions
    for i, word in enumerate(AXES):
        values[i] = 3.0 if word in text else 0.0
    values[len(AXES)] = 0.5  # a shared small component, so no vector is zero
    return EmbedResponse(values, max(1, len(text) // 4))


CONCEPTS = [
    ("MAT", "Mathematics", 1, None),
    ("MAT.FUNC", "Functions", 2, "MAT"),
    ("MAT.FUNC.DOMAIN", "Domain of a function", 5, "MAT.FUNC"),
    ("MAT.FUNC.RANGE", "Range of a function", 5, "MAT.FUNC"),
    ("PHY", "Physics", 1, None),
    ("PHY.NLM", "Newton's laws: force and motion", 5, "PHY"),
    ("CHE", "Chemistry", 1, None),
    ("CHE.EQ", "Chemical equilibrium", 5, "CHE"),
]
QUESTIONS = [
    ("Q1", "Mathematics", "Find the domain of f(x) = 1/(x-2)."),
    ("Q2", "Mathematics", "What is the domain of sqrt(x)?"),
    ("Q3", "Physics", "A force of 10 N acts on a 2 kg mass. Use Newton's second law."),
    ("Q4", "Chemistry", "Write the equilibrium constant for the reaction."),
]


def seed(database_url: str) -> None:
    with psycopg.connect(database_url, autocommit=True) as conn:
        for concept_id, name, level, parent in CONCEPTS:
            subject = {"MAT": "Mathematics", "PHY": "Physics", "CHE": "Chemistry"}[concept_id[:3]]
            conn.execute(
                "INSERT INTO concept_nodes (concept_id, subject, level, parent_id, name) "
                "VALUES (%s, %s, %s, %s, %s)",
                (concept_id, subject, level, parent, name),
            )
        for n, (question_id, subject, text) in enumerate(QUESTIONS):
            conn.execute(
                "INSERT INTO questions (question_id, exam_type, subject, question_text, "
                "question_type, correct_answer, order_in_paper) "
                "VALUES (%s, 'jee_mains', %s, %s, 'MCQ', 'A', %s)",
                (question_id, subject, text, n + 1),
            )


@pytest.fixture
async def pool(database_url: str) -> AsyncIterator[Pool]:
    migrate.main(["upgrade", "head"])
    seed(database_url)
    async with AsyncConnectionPool(database_url, min_size=1, max_size=4, open=False) as p:
        yield p


def make_store(pool: Pool) -> tuple[VectorStore, FakeProvider]:
    provider = FakeProvider()
    provider.embed_script = keyword_vector
    gateway = Gateway(
        provider,
        Ledger(pool),
        load_routing(),
        "api-studio",
        Decimal(25),
        ("global", None),
        today=lambda: datetime.datetime(2026, 11, 25, 12, tzinfo=datetime.UTC),
    )
    return VectorStore(Embedder(gateway, load_embedding_route()), pool), provider


def query(database_url: str, sql: str, *args: object) -> list[tuple[object, ...]]:
    with psycopg.connect(database_url) as conn:
        return conn.execute(sql, args).fetchall()


# --- backfill --------------------------------------------------------------------------------


async def test_backfill_embeds_every_concept_with_its_path_and_stamp(
    pool: Pool, database_url: str
) -> None:
    store, provider = make_store(pool)

    done = await store.backfill("concepts")

    assert (done.embedded, done.up_to_date, done.remaining) == (8, 0, 0)
    assert done.cost_usd > 0
    domain = next(r for r in provider.embeds if "Domain" in r.text)
    assert domain.text == concept_text(
        "Mathematics", "Mathematics > Functions > Domain of a function"
    )
    assert (domain.task_type, domain.title, domain.dimensions) == (
        "RETRIEVAL_DOCUMENT",
        "Domain of a function",
        768,
    )
    rows = query(
        database_url,
        "SELECT DISTINCT embedding_model, embedding_dim, embedding_task, vector_dims(embedding), "
        "round((embedding <#> embedding)::numeric, 6) FROM concept_nodes",
    )
    # stamped, 768-d, and unit length (negative inner product with itself is -1)
    assert rows == [("gemini-embedding-001", 768, "RETRIEVAL_DOCUMENT", 768, -1)]
    assert query(
        database_url,
        "SELECT count(*) FROM llm_calls WHERE task = 'embed' AND prompt_version IS NULL "
        "AND entity_type = 'concept' AND status = 'ok'",
    ) == [(8,)]


async def test_only_missing_or_stale_vectors_are_redone(pool: Pool, database_url: str) -> None:
    store, provider = make_store(pool)
    await store.backfill("concepts")
    calls = len(provider.embeds)

    unchanged = await store.backfill("concepts")
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute(
            "UPDATE concept_nodes SET name = 'Range (codomain image)' "
            "WHERE concept_id = 'MAT.FUNC.RANGE'"
        )
        conn.execute(
            "UPDATE concept_nodes SET embedding_model = 'older-model' WHERE concept_id = 'CHE.EQ'"
        )
    changed = await store.backfill("concepts")

    assert (unchanged.embedded, unchanged.up_to_date) == (0, 8)
    # the renamed concept is a new call; the restamped one has unchanged text, so its vector
    # comes back from the result cache without calling the model
    assert len(provider.embeds) == calls + 1
    assert (changed.embedded, changed.up_to_date) == (2, 6)


async def test_backfill_by_id_and_unknown_ids(pool: Pool) -> None:
    store, provider = make_store(pool)

    done = await store.backfill("questions", ["Q1", "Q3"])
    with pytest.raises(UnknownEntity, match="Q9"):
        await store.backfill("questions", ["Q1", "Q9"])
    with pytest.raises(UnknownEntity, match="no ids"):
        await store.backfill("questions", [])

    assert done.embedded == 2
    assert {r.task_type for r in provider.embeds} == {"SEMANTIC_SIMILARITY"}


async def test_a_failure_writes_no_vectors_at_all(pool: Pool, database_url: str) -> None:
    store, provider = make_store(pool)

    def script(request: EmbedRequest) -> EmbedResponse:
        if "equilibrium" in request.text:
            raise ProviderError(400, False, "refused")
        return keyword_vector(request)

    provider.embed_script = script

    with pytest.raises(ProviderError, match="refused"):
        await store.backfill("questions")
    assert query(
        database_url, "SELECT count(*) FROM questions WHERE question_embedding IS NOT NULL"
    ) == [(0,)]


def test_a_vector_without_its_stamp_is_refused(pool: Pool, database_url: str) -> None:
    vector = "[" + ",".join(["0.1"] * 768) + "]"

    with psycopg.connect(database_url) as conn, pytest.raises(psycopg.errors.CheckViolation):
        conn.execute(
            "UPDATE questions SET question_embedding = %s::vector WHERE question_id = 'Q1'",
            (vector,),
        )


# --- search ----------------------------------------------------------------------------------


async def test_concept_search_orders_by_similarity_and_filters(pool: Pool) -> None:
    store, provider = make_store(pool)
    await store.backfill("concepts")

    hits, embedding = await store.search_concepts("where is 1/(x-2) defined? its domain", k=3)
    physics, _ = await store.search_concepts("net force on a block", subject="Physics")
    leaves, _ = await store.search_concepts("functions", level=5, k=50)

    assert hits[0].concept_id == "MAT.FUNC.DOMAIN"
    assert [h.similarity for h in hits] == sorted((h.similarity for h in hits), reverse=True)
    assert len(hits) == 3
    assert provider.embeds[-3].task_type == "RETRIEVAL_QUERY"
    assert math.isclose(sum(v * v for v in embedding.values), 1.0)
    assert [h.concept_id for h in physics] == ["PHY.NLM", "PHY"]
    assert {h.subject for h in physics} == {"Physics"}
    assert {h.level for h in leaves} == {5}


async def test_vectors_from_another_model_are_never_compared(pool: Pool, database_url: str) -> None:
    store, _ = make_store(pool)
    await store.backfill("concepts")
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute(
            "UPDATE concept_nodes SET embedding_model = 'older-model' "
            "WHERE concept_id = 'MAT.FUNC.DOMAIN'"
        )

    hits, _ = await store.search_concepts("domain", k=50)

    assert "MAT.FUNC.DOMAIN" not in {h.concept_id for h in hits}
    assert len(hits) == 7


async def test_question_search_by_text_or_by_a_stored_question(pool: Pool) -> None:
    store, _ = make_store(pool)
    await store.backfill("questions")

    by_text, _ = await store.search_questions(k=2, query="the domain of a log function")
    by_id, embedding = await store.search_questions(k=10, question_id="Q1")
    maths, _ = await store.search_questions(k=10, question_id="Q1", subject="Mathematics")

    assert [h.question_id for h in by_text] == ["Q1", "Q2"]  # equal scores: by id
    assert embedding is None  # the stored vector was used, nothing new was embedded
    assert by_id[0].question_id == "Q2"
    assert "Q1" not in {h.question_id for h in by_id}
    assert {h.question_id for h in maths} == {"Q2"}


async def test_question_search_needs_a_known_embedded_question(
    pool: Pool, database_url: str
) -> None:
    store, _ = make_store(pool)

    with pytest.raises(UnknownEntity):
        await store.search_questions(question_id="Q9")
    with pytest.raises(NotEmbedded):
        await store.search_questions(question_id="Q1")


# --- the endpoints ---------------------------------------------------------------------------


@pytest.fixture
def api(database_url: str, tmp_path: Path) -> TestClient:
    migrate.main(["upgrade", "head"])
    seed(database_url)
    dev_token.init(tmp_path)
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES "
            "('ops-1', 'ops', 'test'), ('student-1', 'student', 'test')"
        )
    client = TestClient(create_app(make_settings(tmp_path, database_url=database_url)))
    client.headers["X-Keys"] = str(tmp_path)
    return client


def as_user(client: TestClient, uid: str) -> dict[str, str]:
    minted = dev_token.mint(Path(client.headers["X-Keys"]), uid, "test-project")
    return {"Authorization": f"Bearer {minted}"}


def test_the_embedding_endpoints_end_to_end(api: TestClient) -> None:
    with api:
        ops = as_user(api, "ops-1")
        embedded = api.post(
            "/v1/embeddings",
            json={"task_type": "RETRIEVAL_DOCUMENT", "texts": [{"text": "Domain", "title": "D"}]},
            headers=ops,
        )
        filled = api.post("/v1/embeddings/backfill", json={"kind": "questions"}, headers=ops)
        concepts = api.post("/v1/embeddings/backfill", json={"kind": "concepts"}, headers=ops)
        found = api.post("/v1/search/concepts", json={"query": "domain", "k": 2}, headers=ops)
        similar = api.post("/v1/search/questions", json={"question_id": "Q1"}, headers=ops)

    body = embedded.json()
    assert embedded.status_code == 200, embedded.text
    assert (body["model"], body["dimensions"], len(body["embeddings"][0]["values"])) == (
        "gemini-embedding-001",
        768,
        768,
    )
    assert filled.json()["embedded"] == 4
    assert concepts.json()["embedded"] == 8
    assert found.status_code == 200, found.text
    assert len(found.json()["results"]) == 2
    assert similar.json()["results"][0]["question_id"] != "Q1"


def test_embedding_endpoint_errors(api: TestClient) -> None:
    with api:
        ops = as_user(api, "ops-1")
        student = api.post(
            "/v1/search/concepts", json={"query": "x"}, headers=as_user(api, "student-1")
        )
        both = api.post(
            "/v1/search/questions", json={"query": "x", "question_id": "Q1"}, headers=ops
        )
        unknown = api.post("/v1/search/questions", json={"question_id": "Q9"}, headers=ops)
        bare = api.post("/v1/search/questions", json={"question_id": "Q1"}, headers=ops)
        titled = api.post(
            "/v1/embeddings",
            json={"task_type": "RETRIEVAL_QUERY", "texts": [{"text": "x", "title": "t"}]},
            headers=ops,
        )
        missing = api.post(
            "/v1/embeddings/backfill", json={"kind": "concepts", "ids": ["NOPE"]}, headers=ops
        )

    assert (student.status_code, student.json()["code"]) == (403, "forbidden")
    assert both.status_code == 422
    assert (unknown.status_code, unknown.json()["code"]) == (404, "not_found")
    assert (bare.status_code, bare.json()["code"]) == (409, "not_embedded")
    assert (titled.status_code, titled.json()["code"]) == (422, "invalid_embedding")
    assert (missing.status_code, missing.json()["code"]) == (404, "not_found")


async def test_fixture_rows_are_never_embedded_or_returned(pool: Pool, database_url: str) -> None:
    """B29 decision 1: fixture content shares the tables but never enters build-time search."""
    from kshitij.content import fixture

    with psycopg.connect(database_url, autocommit=True) as conn:
        fixture.load(conn, fixture.read_spec(), "test")
    store, _ = make_store(pool)

    concepts = await store.backfill("concepts")
    questions = await store.backfill("questions")
    with psycopg.connect(database_url, autocommit=True) as conn:  # even with stolen vectors
        stamp = (
            "embedding_model = r.embedding_model, embedding_dim = r.embedding_dim, "
            "embedding_task = r.embedding_task, embedding_text_sha256 = r.embedding_text_sha256, "
            "embedded_at = r.embedded_at"
        )
        conn.execute(
            "UPDATE concept_nodes f SET embedding = r.embedding, "  # noqa: S608 - fixed text
            + stamp
            + " FROM concept_nodes r WHERE f.fixture AND r.concept_id = 'MAT.FUNC.DOMAIN'"
        )
        conn.execute(
            "UPDATE questions f SET question_embedding = r.question_embedding, "  # noqa: S608
            + stamp
            + " FROM questions r WHERE f.fixture AND r.question_id = "
            "(SELECT min(question_id) FROM questions WHERE NOT fixture)"
        )
    concept_hits, _ = await store.search_concepts("domain of a function", k=50)
    question_hits, _ = await store.search_questions(query="domain", k=50)

    assert (concepts.embedded, questions.embedded) == (8, len(QUESTIONS))
    assert not any(h.concept_id.startswith("FIX.") for h in concept_hits)
    assert not any(h.question_id.startswith("FIX_") for h in question_hits)
