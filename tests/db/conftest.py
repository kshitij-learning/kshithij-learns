"""Real Postgres + pgvector for migration tests (baseline §15.3, integration level).

One container per test session; every test gets its own empty database, so tests cannot
leak schema into each other. The image is the one docker-compose.yml pins.
"""

import re
import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from testcontainers.community.postgres import PostgresContainer

COMPOSE = Path(__file__).parents[2] / "docker-compose.yml"


def pinned_image() -> str:
    match = re.search(r"image: (pgvector/pgvector:\S+)", COMPOSE.read_text())
    if match is None:
        raise RuntimeError("no pgvector image pinned in docker-compose.yml")
    return match.group(1)


@pytest.fixture(scope="session")
def server() -> Iterator[str]:
    """URL of the container's maintenance database, used only to create test databases."""
    with PostgresContainer(pinned_image(), driver=None) as container:
        host = container.get_container_host_ip()
        port = container.get_exposed_port(5432)
        yield f"postgresql://{container.username}:{container.password}@{host}:{port}"


@pytest.fixture
def database_url(server: str, monkeypatch: pytest.MonkeyPatch) -> str:
    name = f"t_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(f"{server}/postgres", autocommit=True) as admin:
        admin.execute(f"CREATE DATABASE {name}")
    url = f"{server}/{name}"
    monkeypatch.setenv("DATABASE_URL", url)
    return url
