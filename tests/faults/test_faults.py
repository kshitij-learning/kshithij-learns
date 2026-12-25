"""Fault injection (B52): what a student and an operator see when Gemini, the database or Model
Armor fails. The real app on a real Postgres; only the failing dependency is replaced."""

import asyncio
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest
from fastapi import FastAPI

from kshitij.content import fixture
from kshitij.db import demo_seed, migrate
from kshitij.llm.types import ProviderError, ProviderRequest, ProviderResponse
from kshitij.main import create_app
from kshitij.tutor.guards import BLOCKED, ModelArmor
from tests.kernel.conftest import make_settings
from tests.practice.conftest import CHAPTER, VERSION
from tests.tutor.conftest import parse
from tools import dev_token

NEXT = f"/v1/practice/next?concept_id={CHAPTER}"


@pytest.fixture
def keys(database_url: str, tmp_path: Path) -> Path:
    migrate.main(["upgrade", "head"])
    dev_token.init(tmp_path)
    with psycopg.connect(database_url, autocommit=True) as conn:
        fixture.load(conn, fixture.read_spec(), "owner")
        demo_seed.student(conn, "student-a", "student-a", "test")
        conn.execute(
            "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES ('ops-1', 'ops', 't')"
        )
    return tmp_path


class Running:
    def __init__(self, app: FastAPI, http: httpx.AsyncClient, keys: Path) -> None:
        self.app, self.http, self.keys = app, http, keys

    def auth(self, uid: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {dev_token.mint(self.keys, uid, 'test-project')}"}

    async def practise(self) -> httpx.Response:
        return await self.http.get(NEXT, headers=self.auth("student-a"))

    async def generate(self) -> httpx.Response:
        body = {"task": "smoke", "prompt_version": "v1", "tier": "fill",
                "variables": {"a": "2", "b": "3"}}  # fmt: skip
        return await self.http.post("/v1/llm/generate", json=body, headers=self.auth("ops-1"))


@asynccontextmanager
async def running(url: str, keys: Path, **settings: object) -> AsyncIterator[Running]:
    app = create_app(make_settings(keys, database_url=url, content_version=VERSION, **settings))
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://api", timeout=60) as http,
    ):
        yield Running(app, http, keys)


# --- Gemini down -----------------------------------------------------------------------------


async def test_gemini_failing_opens_the_breaker_and_practice_goes_on(
    database_url: str, keys: Path
) -> None:
    calls = 0

    async def down(_: ProviderRequest) -> ProviderResponse:
        nonlocal calls
        calls += 1
        raise ProviderError(503, True, "unavailable")

    async with running(database_url, keys) as up:
        up.app.state.gateway.provider.generate = down
        up.app.state.gateway.retry_policy = type(up.app.state.gateway.retry_policy)(
            attempts=3, base_delay=0.001, max_delay=0.002
        )
        refused = [(await up.generate()).status_code for _ in range(4)]
        practice = await up.practise()
        status = await up.http.get("/v1/ops/status", headers=up.auth("ops-1"))

    assert all(code in (502, 503) for code in refused), refused
    assert calls == 5  # then the breaker refuses without calling
    assert [b["state"] for b in status.json()["breakers"]] == ["open"]
    assert practice.status_code == 200


async def test_gemini_hanging_holds_no_database_connection(database_url: str, keys: Path) -> None:
    """The worst case: calls that neither answer nor fail. With two connections in the pool
    and many calls waiting, practice must still be served."""
    release = asyncio.Event()

    async def hang(_: ProviderRequest) -> ProviderResponse:
        await release.wait()
        raise ProviderError(503, True, "gave up")

    async with running(database_url, keys, db_pool_max_size=2) as up:
        up.app.state.gateway.provider.generate = hang
        await up.practise()  # warm the content cache
        stuck = [asyncio.create_task(up.generate()) for _ in range(20)]
        await asyncio.sleep(0.5)
        started = time.perf_counter()
        served = [await up.practise() for _ in range(10)]
        took = time.perf_counter() - started
        for task in stuck:
            task.cancel()
        await asyncio.gather(*stuck, return_exceptions=True)
        release.set()

    assert {r.status_code for r in served} == {200}
    assert took < 2, f"10 practice requests took {took:.1f}s"


# --- the database slow, full or gone ---------------------------------------------------------


@contextmanager
def locked(url: str, table: str) -> Iterator[None]:
    """Every query on the table waits, as on an overloaded database."""
    with psycopg.connect(url) as conn:
        conn.execute(f"LOCK TABLE {table} IN ACCESS EXCLUSIVE MODE")
        yield
        conn.rollback()


async def test_a_slow_database_sheds_load_and_recovers(database_url: str, keys: Path) -> None:
    settings = {"db_pool_max_size": 2, "db_statement_timeout_ms": 700}
    async with running(database_url, keys, **settings) as up:
        question = (await up.practise()).json()["question"]
        body = {"question_id": question["question_id"]}
        body |= (
            {"option_label": question["options"][0]["label"]}
            if question["options"]
            else {"numeric_answer": "1"}
        )
        headers = {**up.auth("student-a"), "Idempotency-Key": "same-key"}

        with locked(database_url, "student_answers"):
            started = time.perf_counter()
            replies = await asyncio.gather(
                up.http.post("/v1/answers", json=body, headers=headers),
                *(up.practise() for _ in range(12)),
            )
            took = time.perf_counter() - started
            alive = await up.http.get("/healthz")
        again = await up.http.post("/v1/answers", json=body, headers=headers)
        after = await up.practise()

    assert {r.status_code for r in replies} == {503}
    assert {r.json()["code"] for r in replies} == {"database_busy"}
    assert {r.headers["retry-after"] for r in replies} == {"2"}
    assert took < 6, f"students waited {took:.1f}s to be told"
    assert alive.status_code == 200
    # The answer that failed was not half-saved: the same key now saves it, once.
    assert (again.status_code, after.status_code) == (201, 200)
    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT count(*) FROM student_answers").fetchone() == (1,)


async def test_a_database_restart_costs_one_request(database_url: str, keys: Path) -> None:
    async with running(database_url, keys) as up:
        await asyncio.gather(*(up.practise() for _ in range(5)))
        with psycopg.connect(database_url, autocommit=True) as conn:
            conn.execute(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = current_database() AND pid <> pg_backend_pid()"
            )
        after = [(await up.practise()).status_code for _ in range(8)]
    assert after == [503] + [200] * 7


# --- Model Armor down ------------------------------------------------------------------------


async def test_model_armor_failing_closes_the_tutor_only(database_url: str, keys: Path) -> None:
    posts = 0

    def down(verb: str, body: dict[str, Any]) -> dict[str, Any]:
        nonlocal posts
        posts += 1
        raise ConnectionError("no route")

    async with running(database_url, keys, tutor_enabled=True) as up:
        screen = ModelArmor("projects/p/locations/asia-south1/templates/t")
        screen._post = down  # type: ignore[method-assign]
        up.app.state.tutor_screen = screen
        replies = [
            await up.http.post(
                "/v1/tutor/messages", json={"text": "Why?"}, headers=up.auth("student-a")
            )
            for _ in range(7)
        ]
        practice = await up.practise()

    for reply in replies:
        events = parse(reply.text)
        assert "".join(d["text"] for e, d in events if e == "answer") == BLOCKED
        assert next(d for e, d in events if e == "done")["outcome"] == "blocked"
    assert posts == 5  # then its breaker is open, and the refusal is immediate
    assert practice.status_code == 200
    with psycopg.connect(database_url) as conn:  # no message reached the model
        assert conn.execute("SELECT count(*) FROM llm_calls").fetchone() == (0,)
