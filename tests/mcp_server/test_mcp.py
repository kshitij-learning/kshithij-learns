"""The MCP server over HTTP with the real client library (B33): sign-in, role scoping, that
nothing can be written, and each tool against a real Postgres."""

import asyncio
import json
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx2
import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mcp.client.client import Client
from mcp.client.streamable_http import streamable_http_client

from kshitij.db import migrate
from kshitij.main import create_app
from kshitij.mcp_server import tools
from tests.kernel.conftest import make_settings
from tools import dev_token

RUN = "00000000-0000-0000-0000-0000000000a1"
EVERYONE = {
    "get_layer_status",
    "get_review_queue",
    "explain_decision",
    "search_concepts",
    "get_concept",
}
SEED = """
INSERT INTO user_roles (auth_uid, role, granted_by) VALUES ('ops-1', 'ops', 't'),
  ('faculty-1', 'faculty', 't'), ('student-1', 'student', 't'), ('worker-1', 'worker', 't');
INSERT INTO concept_nodes (concept_id, subject, level, parent_id, name) VALUES
  ('MAT.SEQ', 'Mathematics', 2, NULL, 'Sequences'),
  ('MAT.SEQ.AP', 'Mathematics', 3, 'MAT.SEQ', 'Arithmetic progression'),
  ('MAT.SEQ.GP', 'Mathematics', 3, 'MAT.SEQ', '100% geometric');
INSERT INTO concept_edges (from_concept_id, to_concept_id, edge_type)
  VALUES ('MAT.SEQ.AP', 'MAT.SEQ.GP', 'prerequisite');
INSERT INTO node_manifest (concept_id, subject, chapter, topic_group, position) VALUES
  ('MAT.SEQ.AP', 'Mathematics', 'MAT.SEQ', 'g', 1),
  ('MAT.SEQ.GP', 'Mathematics', 'MAT.SEQ', 'g', 2);
INSERT INTO layer_status (scope_type, scope_id, layer, state, updated_by)
  VALUES ('node', 'MAT.SEQ.AP', 'L1', 'approved', 't');
INSERT INTO review_items (kind, subject, layer, scope_type, scope_id, concept_id, entity_type,
  entity_id, draft, submitted_by) VALUES ('l1', 'Mathematics', 'L1', 'node', 'MAT.SEQ.GP',
  'MAT.SEQ.GP', 'concept_factsheet', 'MAT.SEQ.GP', '{"secret": "the draft"}', 't');
INSERT INTO pipeline_runs (run_id, pipeline, subject, state, started_by)
  VALUES ('00000000-0000-0000-0000-0000000000a1', 'dummy', 'Mathematics', 'paused', 'ops-1');
INSERT INTO decision_log (kind, entity_type, entity_id, outcome, actor, reason)
  VALUES ('review', 'card', 'C1', 'approved', 'user:faculty-1', 'reads well');
"""


@pytest.fixture
def app(database_url: str, tmp_path: Path) -> FastAPI:
    migrate.main(["upgrade", "head"])
    dev_token.init(tmp_path)
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute(SEED)
    built = create_app(make_settings(tmp_path, database_url=database_url))
    built.state.keys = tmp_path
    return built


def bearer(app: FastAPI, uid: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {dev_token.mint(app.state.keys, uid, 'test-project')}"}


@asynccontextmanager
async def client(app: FastAPI, uid: str, mode: str = "auto") -> AsyncIterator[Client]:
    transport = httpx2.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx2.AsyncClient(transport=transport, headers=bearer(app, uid)) as http,
        Client(streamable_http_client("http://api/mcp", http_client=http), mode=mode) as mcp,
    ):
        yield mcp


async def ask(mcp: Client, name: str, **args: Any) -> dict[str, Any]:
    result = await mcp.call_tool(name, args)
    assert not result.is_error, result.content
    data: dict[str, Any] = result.structured_content
    assert json.loads(result.content[0].text) == data  # type: ignore[union-attr]
    return data


# "legacy" is the initialize handshake most assistants still use.
@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_each_role_is_offered_its_tools_and_all_are_read_only(
    app: FastAPI, mode: str
) -> None:
    async with client(app, "faculty-1", mode) as mcp:
        listed = (await mcp.list_tools()).tools
        denied = await mcp.call_tool("get_cost_summary", {})

    assert {t.name for t in listed} == EVERYONE
    assert all(t.annotations and t.annotations.read_only_hint for t in listed)
    assert denied.is_error
    assert "no tool get_cost_summary" in denied.content[0].text  # type: ignore[union-attr]


async def test_every_tool_answers_ops(app: FastAPI) -> None:
    async with client(app, "ops-1") as mcp:
        names = {t.name for t in (await mcp.list_tools()).tools}
        layers = await ask(mcp, "get_layer_status", chapter_id="MAT.SEQ")
        queue = await ask(mcp, "get_review_queue", subject="Mathematics")
        run = await ask(mcp, "get_run_status", run_id=RUN)
        cost = await ask(mcp, "get_cost_summary", by="model")
        why = await ask(mcp, "explain_decision", entity="card:C1")
        found = await ask(mcp, "search_concepts", query="arith")
        literal = await ask(mcp, "search_concepts", query="0%")
        concept = await ask(mcp, "get_concept", concept_id="MAT.SEQ.GP")
        chapter = await ask(mcp, "get_concept", concept_id="MAT.SEQ")

    assert names == set(tools.TOOLS)
    assert layers["concepts"][0] == {"concept_id": "MAT.SEQ.AP", "layers": {"L1": "approved"}}
    assert [i["entity_id"] for i in queue["pending"]] == ["MAT.SEQ.GP"]
    assert "the draft" not in json.dumps(queue)
    assert (run["state"], run["steps"]) == ("paused", {})
    assert (cost["totals"]["calls"], cost["by_model"]) == (0, [])
    assert [(d["entity"], d["reason"]) for d in why["decisions"]] == [("card:C1", "reads well")]
    assert [c["concept_id"] for c in found["concepts"]] == ["MAT.SEQ.AP"]
    assert [c["concept_id"] for c in literal["concepts"]] == ["MAT.SEQ.GP"]  # % is only a %
    assert concept["prerequisites"] == [
        {"concept_id": "MAT.SEQ.AP", "name": "Arithmetic progression"}
    ]
    assert [c["concept_id"] for c in chapter["children"]] == ["MAT.SEQ.GP", "MAT.SEQ.AP"]


async def test_mistakes_come_back_as_answers_the_assistant_can_read(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*_: Any) -> dict[str, Any]:
        raise RuntimeError("password=hunter2")

    broken_tool = tools.Tool("broken", "x", tools.SearchIn, broken, tools.OPS)
    monkeypatch.setitem(tools.TOOLS, "broken", broken_tool)
    calls: list[tuple[str, dict[str, Any], str]] = [
        ("get_concept", {"concept_id": "MAT.NONE"}, "no concept MAT.NONE"),
        ("get_layer_status", {"chapter_id": "MAT.NONE"}, "no chapter MAT.NONE"),
        ("get_run_status", {"run_id": RUN[:-1] + "2"}, "no run"),
        ("explain_decision", {"entity": "C1"}, "must be"),
        ("get_cost_summary", {"since": "2026-12-25", "until": "2026-12-01"}, "is after"),
        ("search_concepts", {"query": "x"}, "bad arguments"),
        ("get_concept", {"concept_id": "MAT.SEQ", "role": "admin"}, "bad arguments"),
        ("approve", {}, "no tool approve"),
        ("broken", {"query": "xx"}, "the error is in the server's log"),
    ]
    async with client(app, "ops-1") as mcp:
        results = [await mcp.call_tool(name, args) for name, args, _ in calls]

    for result, (name, _, expected) in zip(results, calls, strict=True):
        assert result.is_error, name
        assert expected in result.content[0].text, name  # type: ignore[union-attr]
        assert "hunter2" not in str(result.content)


@pytest.fixture
def http(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as started:
        yield started


INIT = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
ACCEPT = {"Accept": "application/json, text/event-stream"}


def test_the_token_is_checked_before_the_protocol(app: FastAPI, http: TestClient) -> None:
    def post(headers: dict[str, str]) -> tuple[int, str | None]:
        response = http.post("/mcp", json=INIT, headers={**ACCEPT, **headers})
        return response.status_code, response.json().get("code")

    assert post({}) == (401, "unauthenticated")
    assert post({"Authorization": "Basic abc"}) == (401, "unauthenticated")
    assert post({"Authorization": "Bearer nonsense"}) == (401, "unauthenticated")
    assert post(bearer(app, "student-1")) == (403, "forbidden")
    assert post(bearer(app, "worker-1")) == (403, "forbidden")
    assert post(bearer(app, "ops-1")) == (200, None)
    assert http.get("/mcp", headers=bearer(app, "ops-1")).status_code == 405
    big = {**INIT, "params": {"x": "y" * 70_000}}
    headers = {**ACCEPT, **bearer(app, "ops-1")}
    assert http.post("/mcp", json=big, headers=headers).status_code == 413


def test_no_tool_writes_or_reaches_a_model(app: FastAPI, database_url: str) -> None:
    """Every tool runs with the database refusing writes, so a write would fail here."""

    async def run_all() -> None:
        async with client(app, "ops-1") as mcp:
            await ask(mcp, "get_layer_status", chapter_id="MAT.SEQ")
            await ask(mcp, "get_review_queue")
            await ask(mcp, "get_run_status", run_id=RUN)
            await ask(mcp, "get_cost_summary")
            await ask(mcp, "explain_decision", entity="card:C1")
            await ask(mcp, "search_concepts", query="seq")
            await ask(mcp, "get_concept", concept_id="MAT.SEQ")

    with psycopg.connect(database_url, autocommit=True) as conn:
        name = conn.execute("SELECT current_database()").fetchone()
        assert name is not None
        conn.execute(f'ALTER DATABASE "{name[0]}" SET default_transaction_read_only = on')
        asyncio.run(run_all())
        assert conn.execute("SELECT count(*) FROM llm_calls").fetchone() == (0,)
    assert not {n for n in tools.TOOLS if not n.startswith(("get_", "search_", "explain_"))}
