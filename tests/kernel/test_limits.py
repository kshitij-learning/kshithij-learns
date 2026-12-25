"""Input limits and access (B52): who may call at all, how often, and how much they may send."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from kshitij.kernel.auth import Principal
from kshitij.kernel.limits import MAX_BODY
from kshitij.main import create_app
from tests.kernel.conftest import make_settings
from tools import dev_token

OPEN = {"/healthz", "/readyz"}


class Everyone:
    async def load(self, user_id: str) -> Principal:
        return Principal(user_id, frozenset({"ops"}), None)


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    dev_token.init(tmp_path)
    settings = make_settings(tmp_path, tutor_enabled=True, requests_burst=3,
                             requests_per_second=0.5)  # fmt: skip
    app = create_app(settings)
    app.state.principals = Everyone()
    app.state.keys = tmp_path
    return TestClient(app)


def auth(client: TestClient, uid: str) -> dict[str, str]:
    token = dev_token.mint(client.app.state.keys, uid, "test-project")  # type: ignore[attr-defined]
    return {"Authorization": f"Bearer {token}"}


def test_every_route_but_the_probes_refuses_a_caller_without_a_token(client: TestClient) -> None:
    checked = 0
    for path, operations in client.app.openapi()["paths"].items():  # type: ignore[attr-defined]
        if path in OPEN:
            continue
        for method in operations:
            reply = client.request(method, path)  # placeholders and all: sign-in comes first
            assert reply.status_code == 401, f"{method} {path}: {reply.status_code}"
            checked += 1
    assert checked > 60


def test_one_person_is_slowed_down_and_others_are_not(client: TestClient) -> None:
    codes = [client.get("/v1/me", headers=auth(client, "a")).status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]
    slowed = client.get("/v1/me", headers=auth(client, "a"))
    assert slowed.json()["code"] == "rate_limited"
    assert int(slowed.headers["retry-after"]) >= 1
    assert client.get("/v1/me", headers=auth(client, "b")).status_code == 200


def test_a_large_body_is_refused_whatever_it_claims(client: TestClient) -> None:
    def pieces() -> Iterator[bytes]:  # sent in chunks, with no content-length
        for _ in range(MAX_BODY // 65536 + 2):
            yield b"x" * 65536

    big = b"x" * (MAX_BODY + 1)
    headers = {**auth(client, "c"), "Content-Type": "application/json"}
    for content in (big, pieces()):
        reply = client.post("/v1/llm/generate", content=content, headers=headers)
        assert (reply.status_code, reply.json()["code"]) == (413, "too_large")


def test_production_does_not_publish_its_api_description(tmp_path: Path) -> None:
    from kshitij.kernel.config import Settings

    prod = Settings.model_construct(
        gcp_project="p", database_url="postgresql://x@localhost/none", environment="prod"
    )
    client = TestClient(create_app(prod))
    assert {client.get(p).status_code for p in ("/openapi.json", "/docs", "/redoc")} == {404}


def test_api_routes_are_what_the_token_check_walked(client: TestClient) -> None:
    routes = {r.path for r in client.app.routes if isinstance(r, APIRoute)}  # type: ignore[attr-defined]
    documented = set(client.app.openapi()["paths"])  # type: ignore[attr-defined]
    assert routes <= documented
