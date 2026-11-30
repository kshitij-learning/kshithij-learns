"""Kernel unit-test fixtures: an app with in-memory spans, local signing keys and a fake role
store, so no network or database is touched."""

from pathlib import Path
from typing import Annotated
from uuid import UUID

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from kshitij.kernel.auth import Principal, require_roles
from kshitij.kernel.config import Settings
from kshitij.kernel.errors import ApiError
from kshitij.kernel.models import StrictModel
from kshitij.main import create_app
from tools import dev_token

PROJECT = "test-project"
STUDENT_ID = UUID("00000000-0000-4000-8000-000000000001")


class FakePrincipals:
    def __init__(self) -> None:
        self.roles: dict[str, frozenset[str]] = {}

    async def load(self, user_id: str) -> Principal:
        student = STUDENT_ID if "student" in self.roles.get(user_id, frozenset()) else None
        return Principal(user_id, self.roles.get(user_id, frozenset()), student)


class Body(StrictModel):
    name: str


@pytest.fixture(scope="session")
def exporter() -> InMemorySpanExporter:
    return InMemorySpanExporter()


@pytest.fixture(scope="session")
def provider(exporter: InMemorySpanExporter) -> TracerProvider:
    tracer_provider = TracerProvider()
    tracer_provider.add_span_processor(SimpleSpanProcessor(exporter))
    return tracer_provider


@pytest.fixture(scope="session")
def keys(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("keys")
    dev_token.init(directory)
    return directory


def make_settings(keys: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "gcp_project": PROJECT,
        "database_url": "postgresql://unused@127.0.0.1:1/none",
        "auth_jwks_file": str(keys / "jwks.json"),
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


@pytest.fixture
def principals() -> FakePrincipals:
    return FakePrincipals()


@pytest.fixture
def app(
    keys: Path,
    provider: TracerProvider,
    exporter: InMemorySpanExporter,
    principals: FakePrincipals,
) -> FastAPI:
    exporter.clear()
    application = create_app(make_settings(keys), provider)
    application.state.principals = principals

    @application.get("/test/faculty")
    async def faculty_only(
        _: Annotated[Principal, Depends(require_roles("faculty"))],
    ) -> dict[str, str]:
        return {"ok": "faculty"}

    @application.get("/test/staff")
    async def staff(
        _: Annotated[Principal, Depends(require_roles("ops", "admin"))],
    ) -> dict[str, str]:
        return {"ok": "staff"}

    @application.post("/test/body")
    async def body(payload: Body) -> dict[str, str]:
        return {"name": payload.name}

    @application.get("/test/teapot")
    async def teapot() -> None:
        raise ApiError(418, "teapot", "Short and stout.")

    @application.get("/test/boom")
    async def boom() -> None:
        raise RuntimeError("secret internal detail")

    return application


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    # Not entered as a context manager: the lifespan (and so the pool) never starts.
    return TestClient(app, raise_server_exceptions=False)


def token(keys: Path, uid: str = "user-1", **kwargs: object) -> str:
    return dev_token.mint(keys, uid, PROJECT, **kwargs)  # type: ignore[arg-type]
