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
    }
    assert app.state.schema_head == schema_head() == "0008"
