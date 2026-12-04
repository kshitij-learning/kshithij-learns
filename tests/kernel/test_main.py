from pathlib import Path

from kshitij.db.migrate import schema_head
from kshitij.main import create_app
from tests.kernel.conftest import make_settings


def test_app_serves_the_kernel_routes(keys: Path) -> None:
    app = create_app(make_settings(keys))

    paths = set(app.openapi()["paths"])
    assert paths == {
        "/healthz",
        "/readyz",
        "/v1/me",
        "/v1/llm/generate",
        "/v1/llm/batches",
        "/v1/llm/batches/{batch_id}",
        "/v1/embeddings",
        "/v1/embeddings/backfill",
        "/v1/search/concepts",
        "/v1/search/questions",
        "/v1/cost/summary",
        "/v1/cost/by/{dimension}",
        "/v1/cost/entity/{entity_type}/{entity_id}",
        "/v1/cost/estimates",
        "/v1/decisions",
        "/v1/decisions/explain",
        "/v1/runs",
        "/v1/runs/{run_id}",
        "/v1/runs/{run_id}/pause",
        "/v1/runs/{run_id}/resume",
        "/v1/steps/{step_id}/execute",
        "/v1/manifest",
        "/v1/manifest/{concept_id}/layers",
        "/v1/manifest/lock",
        "/v1/review/items",
        "/v1/review/items/{item_id}",
        "/v1/review/items/{item_id}/approve",
        "/v1/review/items/{item_id}/edit",
        "/v1/review/items/{item_id}/reject",
        "/v1/review/items/bulk",
        "/v1/build/contracts",
        "/v1/build/{contract}/run",
        "/v1/papers",
        "/v1/papers/import",
        "/v1/papers/{paper_id}",
        "/v1/papers/{paper_id}/pages/{page}",
        "/v1/papers/{paper_id}/parse",
        "/v1/papers/{paper_id}/transcribe",
        "/v1/papers/{paper_id}/transcription",
        "/v1/papers/{paper_id}/validate",
        "/v1/graph/{subject}",
        "/v1/graph/{subject}/hierarchy",
        "/v1/graph/{subject}/properties",
        "/v1/graph/{subject}/edges",
        "/v1/graph/{subject}/lock",
        "/v1/review/stats",
        "/v1/practice/next",
        "/v1/answers",
        "/v1/reports/{answer_id}",
        "/v1/chapter-tests",
        "/v1/chapter-tests/{test_id}",
        "/v1/chapter-tests/{test_id}/finish",
        "/v1/probes/{probe_id}/answer",
        "/v1/me/gaps",
        "/v1/topics",
        "/v1/demo/seed",
        "/v1/demo/reset",
    }
    assert app.state.schema_head == schema_head() == "0020"
