"""The Kshitij API application factory. Run with `uvicorn --factory kshitij.main:create_app`."""

import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from opentelemetry.sdk.trace import TracerProvider

from kshitij.build import api as build_api
from kshitij.build.contract import Contract
from kshitij.build.loop import BuildLoop
from kshitij.content import api as content_api
from kshitij.content.chapters import Chapters
from kshitij.content.live import LiveVersions
from kshitij.content.matching import MATCH_KINDS, Matcher
from kshitij.content.release import RELEASE_KINDS, Releases
from kshitij.db.migrate import schema_head
from kshitij.explain import api as explain_api
from kshitij.graph import api as graph_api
from kshitij.graph.builder import GRAPH_KINDS, GraphBuilder
from kshitij.kernel import auth, errors, health, telemetry
from kshitij.kernel.config import Settings
from kshitij.kernel.db import create_pool
from kshitij.kernel.limits import BodyLimit
from kshitij.kernel.logs import configure_logging
from kshitij.kernel.timing import ServerTiming
from kshitij.layers import api as layers_api
from kshitij.layers.bakeoff import BAKEOFF_KINDS, BakeoffBuilder
from kshitij.layers.builder import LAYER_KINDS, LayerBuilder
from kshitij.layers.vocabulary import VOCABULARY_KINDS, VocabularyBuilder
from kshitij.llm import api as llm_api
from kshitij.llm import embeddings_api
from kshitij.llm.batch import Batches
from kshitij.llm.embeddings import Embedder
from kshitij.llm.fake import FakeProvider
from kshitij.llm.gateway import Gateway
from kshitij.llm.ledger import Ledger
from kshitij.llm.routing import load_embedding_route, load_routing
from kshitij.llm.types import Provider
from kshitij.llm.vectors import VectorStore
from kshitij.mapping import api as mapping_api
from kshitij.mapping.approval import MAPPING_KINDS
from kshitij.mapping.mapper import Mapper
from kshitij.mcp_server import api as mcp_api
from kshitij.mcp_server.tools import Services
from kshitij.orchestrator import api as orchestrator_api
from kshitij.orchestrator.dag import load_pipelines
from kshitij.orchestrator.engine import Engine
from kshitij.orchestrator.idempotency_store import PostgresIdempotencyStore
from kshitij.orchestrator.queues import CloudTasksQueue, LocalQueue, Queue
from kshitij.orchestrator.steps import DUMMY_HANDLERS
from kshitij.papers import api as papers_api
from kshitij.papers import dedupe_api, keys_api
from kshitij.papers.approval import PAPER_KINDS
from kshitij.papers.dedupe import Dedupe
from kshitij.papers.intake import Intake
from kshitij.papers.keys import AnswerKeys
from kshitij.papers.store import GcsStore, LocalStore, PaperStore
from kshitij.papers.transcriber import Transcriber
from kshitij.practice import api as practice_api
from kshitij.practice import chapter_tests, gap_api, topics
from kshitij.practice.content import ContentCache
from kshitij.resilience.idempotency import Idempotency
from kshitij.resilience.ratelimit import RateLimiter
from kshitij.review import api as review_api
from kshitij.review.model import DUMMY_KINDS
from kshitij.review.queue import ReviewQueue


def create_app(
    settings: Settings | None = None, tracer_provider: TracerProvider | None = None
) -> FastAPI:
    settings = settings or Settings()  # type: ignore[call-arg]  # values come from the environment
    configure_logging(settings)
    pool = create_pool(settings)

    provider = tracer_provider or telemetry.tracer_provider(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await pool.open(wait=False)
        tutor_pool = getattr(app.state, "tutor_pool", None)
        if tutor_pool is not None:
            from kshitij.tutor import wiring

            await wiring.start(app)
        # A session manager runs once, so each start of the app builds its own.
        app.state.mcp = mcp_api.build(Services(pool, app.state.review))
        async with app.state.mcp.run():
            yield
        if tutor_pool is not None:
            await tutor_pool.close()
        await pool.close()
        provider.force_flush()  # Cloud Run sends SIGTERM before an instance goes away

    # Production does not publish its own API description.
    docs = {"openapi_url": None} if settings.environment == "prod" else {}
    app = FastAPI(title="Kshitij API", version="0.0.0", lifespan=lifespan, **docs)  # type: ignore[arg-type]
    app.state.settings = settings
    app.state.pool = pool
    app.state.schema_head = schema_head()
    app.state.verifier = auth.TokenVerifier.from_settings(settings)
    app.state.principals = auth.PostgresPrincipalStore(pool)
    app.state.requests = RateLimiter(
        "requests", settings.requests_per_second, settings.requests_burst
    )
    app.state.gateway = Gateway(
        _provider(settings),
        Ledger(pool),
        load_routing(),
        settings.service_name,
        settings.llm_daily_cap_usd,
        (settings.vertex_location, settings.vertex_fallback_location),
    )
    app.state.batches = Batches(app.state.gateway, pool)
    app.state.embedder = Embedder(app.state.gateway, load_embedding_route())
    app.state.vectors = VectorStore(app.state.embedder, pool)
    queue = _queue(settings)
    app.state.queue = queue
    app.state.engine = Engine(pool, load_pipelines(), dict(DUMMY_HANDLERS), queue)
    if isinstance(queue, LocalQueue):
        queue.bind(app.state.engine.execute)
    app.state.idempotency = Idempotency(PostgresIdempotencyStore(pool))
    kinds = dict(DUMMY_KINDS) | GRAPH_KINDS | PAPER_KINDS | MAPPING_KINDS | LAYER_KINDS
    kinds |= VOCABULARY_KINDS | BAKEOFF_KINDS | MATCH_KINDS | RELEASE_KINDS
    contracts: dict[str, Contract] = {}  # real contracts register here from B10 on
    if settings.environment in ("dev", "staging"):  # B41/B18: demo drafts and dummy, never prod
        from kshitij.build.dummy import DUMMY_CONTRACTS
        from kshitij.demo.review import DEMO_KINDS

        kinds.update(DEMO_KINDS)
        contracts.update(DUMMY_CONTRACTS)
    kinds.update({c.review_kind: c.kind() for c in contracts.values()})
    app.state.review = ReviewQueue(pool, kinds)
    app.state.contracts = contracts
    app.state.build = BuildLoop(app.state.gateway, app.state.gateway.ledger, app.state.review)
    app.state.graph = GraphBuilder(pool, app.state.gateway, app.state.review, app.state.vectors)
    app.state.layers = LayerBuilder(pool, app.state.gateway, app.state.review)
    app.state.vocabulary = VocabularyBuilder(
        pool, app.state.gateway, app.state.review, app.state.layers.scope
    )
    app.state.bakeoff = BakeoffBuilder(
        pool, app.state.gateway, app.state.review, app.state.embedder, app.state.layers.scope
    )
    app.state.matcher = Matcher(pool, app.state.gateway, app.state.review, app.state.layers.scope)
    app.state.live = LiveVersions(pool, settings.content_version)
    app.state.releases = Releases(pool, app.state.review, app.state.layers.scope)
    app.state.chapters = Chapters(pool, app.state.layers.scope, app.state.live)
    app.state.content = ContentCache()
    app.state.intake = Intake(pool, _paper_store(settings))
    app.state.answer_keys = AnswerKeys(pool, app.state.intake)
    app.state.dedupe = Dedupe(pool, app.state.vectors)
    app.state.mapper = Mapper(pool, app.state.gateway, app.state.vectors, app.state.review)
    app.state.transcriber = Transcriber(
        pool, app.state.gateway, app.state.review, app.state.intake.store, app.state.intake
    )

    errors.install(app)
    telemetry.instrument(app, provider)
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(llm_api.router)
    app.include_router(embeddings_api.router)
    app.include_router(explain_api.router)
    app.include_router(orchestrator_api.router)
    app.include_router(review_api.router)
    app.include_router(build_api.router)
    app.include_router(papers_api.router)
    app.include_router(keys_api.router)
    app.include_router(keys_api.import_router)
    app.include_router(dedupe_api.router)
    app.include_router(mapping_api.router)
    app.include_router(graph_api.router)
    app.include_router(layers_api.router)
    app.include_router(layers_api.vocabulary_router)
    app.include_router(layers_api.bakeoff_router)
    app.include_router(layers_api.legacy_router)
    app.include_router(content_api.router)
    app.include_router(practice_api.router)
    app.include_router(chapter_tests.router)
    app.include_router(gap_api.router)
    app.include_router(topics.router)
    mcp_api.install(app)
    if settings.environment in ("dev", "staging"):  # B45: never mounted in prod
        from kshitij.demo import api as demo_api

        app.include_router(demo_api.router)
    if settings.tutor_enabled:  # the chat bulkhead only (B32 decision 3); also the kill switch
        from kshitij.tutor import wiring

        wiring.install(app, settings)
    app.add_middleware(BodyLimit)
    app.add_middleware(ServerTiming)  # outermost: times everything inside
    return app


def _provider(settings: Settings) -> Provider:
    if settings.llm_provider == "fake":
        return FakeProvider()
    from kshitij.llm.vertex import VertexProvider  # the SDK loads only when it is used

    return VertexProvider(settings.gcp_project, settings.llm_batch_bucket)


def _paper_store(settings: Settings) -> PaperStore:
    if settings.papers_bucket:
        return GcsStore(settings.gcp_project, settings.papers_bucket)
    return LocalStore(settings.papers_dir or Path(tempfile.gettempdir()) / "kshitij-papers")


def _queue(settings: Settings) -> Queue:
    if settings.queue_provider == "local":
        return LocalQueue()
    # Settings guarantees both are set for Cloud Tasks.
    return CloudTasksQueue(
        settings.gcp_project,
        settings.tasks_location,
        settings.worker_url or "",
        settings.tasks_service_account or "",
    )
