"""Cost and decision APIs against a real Postgres (B06): every API figure equals the raw
`llm_calls` sums (§15.9), estimate versus actual, the append-only decision log, the explain
chain, pagination, and the HTTP endpoints."""

import datetime
import logging
from collections.abc import AsyncIterator
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg_pool import AsyncConnectionPool

from kshitij.db import migrate
from kshitij.explain.costs import FAILED, MEASURES, Costs
from kshitij.explain.decisions import MAX_DEPTH, Decisions
from kshitij.explain.window import BadQuery, Window
from kshitij.llm.embeddings import Embedder, EmbedText
from kshitij.llm.fake import FakeProvider, json_response
from kshitij.llm.gateway import Call, Gateway
from kshitij.llm.ledger import CallRecord, Decision, Ledger, Pool, record_decision
from kshitij.llm.routing import load_embedding_route, load_routing
from kshitij.llm.types import BudgetExceeded, ProviderError, ProviderRequest, ProviderResponse
from kshitij.main import create_app
from kshitij.resilience import RetryPolicy
from tests.kernel.conftest import make_settings
from tools import dev_token

D = Decimal
WINDOW = Window.of(None, None)


@pytest.fixture
async def pool(database_url: str) -> AsyncIterator[Pool]:
    migrate.main(["upgrade", "head"])
    async with AsyncConnectionPool(database_url, min_size=1, max_size=4, open=False) as p:
        yield p


def raw(database_url: str, sql: str, *args: object) -> list[tuple[object, ...]]:
    with psycopg.connect(database_url) as conn:
        return conn.execute(sql, args).fetchall()


async def produce_traffic(pool: Pool, cap: str = "25") -> Gateway:
    """The B04/B05 smoke calls on the fake provider: live calls, a cache hit, a retry after a
    503, a budget stop, and embeddings."""
    outcomes: list[ProviderResponse | Exception] = [
        json_response({"answer": 5}, input_tokens=1000, output_tokens=50, thinking_tokens=200),
        ProviderError(503, True, "overloaded"),
        json_response({"answer": 7}, input_tokens=900, output_tokens=40),
    ]

    def script(request: ProviderRequest) -> ProviderResponse:
        outcome = outcomes.pop(0) if outcomes else json_response({"answer": 1})
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    gateway = Gateway(
        FakeProvider(script),
        Ledger(pool),
        load_routing(),
        "api-studio",
        D(cap),
        ("global", None),
        retry_policy=RetryPolicy(3, 0.0, 0.0),
    )
    smoke = {"schema": {"type": "object"}, "entity_type": "concept", "entity_id": "K1"}
    await gateway.generate(Call("smoke", "v1", "reason", {"a": "2", "b": "3"}, **smoke))  # type: ignore[arg-type]
    await gateway.generate(Call("smoke", "v1", "reason", {"a": "2", "b": "3"}, **smoke))  # type: ignore[arg-type]
    await gateway.generate(Call("smoke", "v1", "fill", {"a": "4", "b": "3"}, run_id="run-1"))
    embedder = Embedder(gateway, load_embedding_route())
    await embedder.embed_many(
        [
            EmbedText(f"concept {n}", "RETRIEVAL_DOCUMENT", entity_type="concept", entity_id="K1")
            for n in range(3)
        ]
    )
    return gateway


async def test_every_summary_figure_equals_the_raw_ledger_sums(
    pool: Pool, database_url: str
) -> None:
    gateway = await produce_traffic(pool)
    gateway.daily_cap_usd = D("0.0000001")
    with pytest.raises(BudgetExceeded):
        await gateway.generate(Call("smoke", "v1", "fill", {"a": "9", "b": "9"}))

    totals = await Costs(pool).summary(WINDOW)

    ((calls, cost, inp, cached, out, thinking),) = raw(
        database_url,
        "SELECT count(*), sum(cost_usd), sum(input_tokens), sum(cached_tokens), "
        "sum(output_tokens), sum(thinking_tokens) FROM llm_calls",
    )
    ((failed,),) = raw(
        database_url,
        "SELECT coalesce(sum(cost_usd), 0) FROM llm_calls WHERE status = ANY(%s)",
        list(FAILED),
    )
    ((retried,),) = raw(
        database_url, "SELECT coalesce(sum(cost_usd), 0) FROM llm_calls WHERE attempt > 1"
    )
    ((hits,),) = raw(database_url, "SELECT count(*) FROM llm_calls WHERE status = 'cache_hit'")
    ((thinking_usd,),) = raw(
        database_url,
        "SELECT sum(c.thinking_tokens * p.output_per_mtok / 1000000) FROM llm_calls c "
        "JOIN model_prices p USING (price_id)",
    )
    assert (totals.calls, totals.cost_usd) == (calls, cost)
    assert (
        totals.input_tokens,
        totals.cached_tokens,
        totals.output_tokens,
        totals.thinking_tokens,
    ) == (
        inp,
        cached,
        out,
        thinking,
    )
    assert (totals.failed_usd, totals.retry_usd, totals.cache_hits) == (failed, retried, hits)
    assert totals.thinking_usd == D(thinking_usd).quantize(D("0.00000001"))  # type: ignore[arg-type]
    assert totals.thinking_usd == D("0.00075000")  # 200 thinking tokens at $3.75 per million
    # the one cache hit saved what its original call cost
    ((original,),) = raw(
        database_url,
        "SELECT cost_usd FROM llm_calls "
        "WHERE status = 'ok' AND entity_id = 'K1' AND task = 'smoke'",
    )
    assert (totals.cache_hits, totals.saved_usd) == (1, original)
    assert D(str(retried)) > 0  # the 503 retry


@pytest.mark.parametrize(
    "dimension",
    [
        "model",
        "day",
        "status",
        "task",
        "tier",
        "mode",
        "location",
        "service",
        "run",
        "entity_type",
        "prompt_version",
    ],
)
async def test_groups_add_up_to_the_summary(pool: Pool, dimension: str) -> None:
    await produce_traffic(pool)

    groups, cursor = await Costs(pool).by(dimension, WINDOW)  # type: ignore[arg-type]
    total = await Costs(pool).summary(WINDOW)

    assert cursor is None
    assert sum((g.totals.cost_usd for g in groups), D(0)) == total.cost_usd
    assert sum(g.totals.calls for g in groups) == total.calls
    assert [g.totals.cost_usd for g in groups] == sorted(
        (g.totals.cost_usd for g in groups), reverse=True
    )


async def test_group_pages_cover_every_group_once(pool: Pool) -> None:
    await produce_traffic(pool)
    costs = Costs(pool)

    first, cursor = await costs.by("status", WINDOW, limit=1)
    rest, end = await costs.by("status", WINDOW, limit=10, cursor=cursor)
    every, _ = await costs.by("status", WINDOW)

    assert cursor is not None
    assert end is None
    assert [g.key for g in first + rest] == [g.key for g in every]


async def test_a_service_filter_and_an_empty_window(pool: Pool) -> None:
    await produce_traffic(pool)
    costs = Costs(pool)

    other = await costs.summary(WINDOW, service="api-chat")
    old = await costs.summary(Window.of(datetime.date(2025, 1, 1), datetime.date(2025, 1, 31)))

    assert (other.calls, other.cost_usd, old.calls) == (0, D(0), 0)


async def test_an_entity_shows_the_calls_that_produced_it(pool: Pool, database_url: str) -> None:
    await produce_traffic(pool)

    lines, totals, cursor = await Costs(pool).entity("concept", "K1", limit=2)
    more, _, end = await Costs(pool).entity("concept", "K1", cursor=cursor)

    ((count, cost),) = raw(
        database_url,
        "SELECT count(*), sum(cost_usd) FROM llm_calls "
        "WHERE entity_type = 'concept' AND entity_id = 'K1'",
    )
    assert (totals.calls, totals.cost_usd) == (count, cost)
    assert (
        len(lines) + len(more) == count == 5
    )  # two smoke calls (one a cache hit), three embeddings
    assert end is None
    assert {line.task for line in lines + more} == {"smoke", "embed"}


async def test_estimates_compare_cost_per_unit_with_the_plan(pool: Pool) -> None:
    ledger = Ledger(pool)
    price = await ledger.price("gemini-3.8-flash", "global", datetime.date(2026, 12, 1))
    spend = ProviderResponse("{}", "STOP", 100_000, 0, 10_000, 0)  # $0.1125 at $0.75 / $3.75
    for concept, layers in (("K1", 2), ("K2", 2), ("K3", 1)):
        for n in range(layers):
            await ledger.record(
                CallRecord(
                    "build",
                    f"layer_l{n + 1}",
                    None,
                    "reason",
                    "gemini-3.8-flash",
                    "global",
                    1,
                    "ok",
                    entity_type="concept",
                    entity_id=concept,
                    response=spend,
                    price=price,
                )
            )
    for entity_type, entity_id, task in (
        ("paper_chunk", "JEE_A:Mathematics:p1-3", "paper_transcribe"),
        ("paper_chunk", "JEE_A:Physics:p4-6", "build_repair"),
        ("misconceptions", "K1", "build_repair"),
        ("questions", "Q1", "build_repair"),  # option matching has no estimate
        ("chapter", "MAT.CONIC", "graph_hierarchy"),
        ("concept_batch", "MAT.CONIC#1", "graph_properties"),
        ("tutor_conversation", "c-1", "tutor"),
    ):
        await ledger.record(
            CallRecord(
                "build",
                task,
                None,
                "reason",
                "gemini-3.8-flash",
                "global",
                1,
                "ok",
                entity_type=entity_type,
                entity_id=entity_id,
                response=spend,
                price=price,
            )
        )
    # an embedding of the same concepts must not count towards the nine-layer estimate
    await ledger.record(
        CallRecord(
            "build",
            "embed",
            None,
            "embed",
            "m",
            "global",
            1,
            "ok",
            entity_type="concept",
            entity_id="K1",
            response=spend,
            price=price,
        )
    )

    lines = {line.estimate_id: line for line in await Costs(pool).estimates()}

    layer = lines["layer_metadata"]
    assert (layer.units_seen, layer.estimate_usd) == (3, D("0.21"))
    assert layer.actual_usd == (6 * D("0.1125") / 3).quantize(D("0.00000001"))
    assert layer.ratio == (layer.actual_usd / D("0.21")).quantize(D("0.001"))
    # two chunks of one sitting, two passes over one subject, one exchange
    assert (lines["paper_extraction"].units_seen, lines["paper_extraction"].actual_usd) == (
        1,
        D("0.225"),
    )
    assert (lines["concept_graph"].units_seen, lines["concept_graph"].actual_usd) == (1, D("0.225"))
    assert (lines["tutor_exchange"].units_seen, lines["tutor_exchange"].actual_usd) == (
        1,
        D("0.1125"),
    )
    assert (lines["concept_mapping"].units_seen, lines["concept_mapping"].actual_usd) == (0, None)
    assert set(lines) == {
        "concept_graph",
        "layer_metadata",
        "paper_extraction",
        "concept_mapping",
        "tutor_exchange",
    }


# --- decisions -------------------------------------------------------------------------------


def decision(entity: str, *inputs: str, kind: str = "review") -> Decision:
    entity_type, entity_id = entity.split(":", 1)
    return Decision(
        kind,
        entity_type,
        entity_id,
        "approved",
        actor="user:faculty-1",
        inputs_ref=inputs,
        reason=f"why {entity}",
    )


async def test_the_decision_log_is_append_only(pool: Pool, database_url: str) -> None:
    await record_decision(pool, decision("card:C1"))

    with psycopg.connect(database_url) as conn:
        for statement in (
            "UPDATE decision_log SET outcome = 'x'",
            "DELETE FROM decision_log",
            "TRUNCATE decision_log",
        ):
            with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
                conn.execute(statement)
            conn.rollback()
    assert raw(database_url, "SELECT outcome FROM decision_log") == [("approved",)]


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("kind", "guess", "kind"),
        ("actor", "someone", "actor"),
        ("confidence", D("1.5"), "confidence"),
    ],
)
async def test_decisions_are_checked_by_the_database(
    pool: Pool, field: str, value: object, error: str
) -> None:
    bad = Decision(**{**decision("card:C1").__dict__, field: value})

    with pytest.raises(psycopg.errors.CheckViolation, match=error):
        await record_decision(pool, bad)


async def test_explain_walks_back_through_inputs_and_adds_their_costs(pool: Pool) -> None:
    gateway = await produce_traffic(pool)  # concept K1 has 5 calls
    for d in (
        decision("card:C1", "misconception:M1", "option:O1", "not-a-ref"),
        decision("misconception:M1", "concept:K1", "card:C1"),  # a cycle back to the card
        decision("concept:K1", kind="concept_mapping"),
        decision("concept:K9"),  # unrelated
    ):
        await record_decision(pool, d)

    found = await Decisions(pool).explain("card:C1")

    assert [(depth, d.entity_type, d.entity_id) for depth, d in found.decisions] == [
        (0, "card", "C1"),
        (1, "misconception", "M1"),
        (2, "concept", "K1"),
    ]
    assert [(e.entity_type, e.entity_id, e.depth) for e in found.entities] == [
        ("card", "C1", 0),
        ("misconception", "M1", 1),
        ("option", "O1", 1),
        ("concept", "K1", 2),
    ]
    k1 = await Costs(pool).entity("concept", "K1")
    assert found.cost_usd == k1[1].cost_usd > 0
    assert found.unreadable_refs == ["not-a-ref"]
    assert not found.truncated
    assert gateway.service == "api-studio"


async def test_explain_stops_after_ten_steps(pool: Pool) -> None:
    for n in range(MAX_DEPTH + 3):
        await record_decision(pool, decision(f"step:{n}", f"step:{n + 1}"))

    found = await Decisions(pool).explain("step:0")

    assert found.truncated
    assert max(depth for depth, _ in found.decisions) == MAX_DEPTH
    assert max(e.depth for e in found.entities) == MAX_DEPTH


async def test_decisions_list_newest_first_with_filters_and_pages(pool: Pool) -> None:
    for n in range(5):
        await record_decision(
            pool, decision(f"card:C{n}", kind="review" if n % 2 else "gate_block")
        )
    log = Decisions(pool)

    first, cursor = await log.list(WINDOW, limit=2)
    second, cursor2 = await log.list(WINDOW, limit=2, cursor=cursor)
    third, end = await log.list(WINDOW, limit=2, cursor=cursor2)
    blocks, _ = await log.list(WINDOW, kind="gate_block")
    one, _ = await log.list(WINDOW, entity="card:C3")

    assert [d.entity_id for d in first + second + third] == ["C4", "C3", "C2", "C1", "C0"]
    assert end is None
    assert [d.entity_id for d in blocks] == ["C4", "C2", "C0"]
    assert [d.entity_id for d in one] == ["C3"]
    with pytest.raises(BadQuery):
        await log.list(WINDOW, entity="C3")


# --- the endpoints ---------------------------------------------------------------------------


@pytest.fixture
def api(database_url: str, tmp_path: Path) -> TestClient:
    migrate.main(["upgrade", "head"])
    dev_token.init(tmp_path)
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES "
            "('ops-1', 'ops', 'test'), ('admin-1', 'admin', 'test'), "
            "('faculty-1', 'faculty', 'test'), ('student-1', 'student', 'test')"
        )
    client = TestClient(create_app(make_settings(tmp_path, database_url=database_url)))
    client.headers["X-Keys"] = str(tmp_path)
    return client


def as_user(client: TestClient, uid: str) -> dict[str, str]:
    minted = dev_token.mint(Path(client.headers["X-Keys"]), uid, "test-project")
    return {"Authorization": f"Bearer {minted}"}


def test_the_cost_endpoints_explain_the_smoke_calls(api: TestClient, database_url: str) -> None:
    body = {
        "task": "smoke",
        "prompt_version": "v1",
        "tier": "fill",
        "variables": {"a": "2", "b": "3"},
        "entity_type": "concept",
        "entity_id": "K1",
    }
    with api:
        ops = as_user(api, "ops-1")
        api.post("/v1/llm/generate", json=body, headers=ops)
        api.post("/v1/llm/generate", json=body, headers=ops)  # a cache hit
        api.post(
            "/v1/embeddings",
            json={"task_type": "RETRIEVAL_QUERY", "texts": [{"text": "x"}]},
            headers=ops,
        )
        summary = api.get("/v1/cost/summary", headers=ops).json()
        by_task = api.get("/v1/cost/by/task", headers=ops).json()
        entity = api.get("/v1/cost/entity/concept/K1", headers=ops).json()
        estimates = api.get("/v1/cost/estimates", headers=ops).json()

    ((calls, cost),) = raw(database_url, "SELECT count(*), sum(cost_usd) FROM llm_calls")
    assert (summary["totals"]["calls"], D(summary["totals"]["cost_usd"])) == (calls, cost)
    assert summary["totals"]["cache_hits"] == 1
    assert {g["key"] for g in by_task["groups"]} == {"smoke", "embed"}
    assert sum(D(g["totals"]["cost_usd"]) for g in by_task["groups"]) == cost
    assert [c["status"] for c in entity["calls"]] == ["ok", "cache_hit"]
    assert {e["status"] for e in estimates["estimates"]} == {"no data yet"}


def test_every_estimate_has_a_measure(database_url: str) -> None:
    migrate.main(["upgrade", "head"])
    ids = {str(r[0]) for r in raw(database_url, "SELECT estimate_id FROM cost_estimates")}
    assert ids == set(MEASURES)


def test_the_status_page_at_a_glance(api: TestClient, database_url: str) -> None:
    with api:
        ops = as_user(api, "ops-1")
        before = api.get("/v1/ops/status", headers=ops).json()
        api.post(
            "/v1/llm/generate",
            json={
                "task": "smoke",
                "prompt_version": "v1",
                "tier": "fill",
                "variables": {"a": "2", "b": "3"},
            },
            headers=ops,
        )
        with psycopg.connect(database_url, autocommit=True) as conn:
            conn.execute(
                "INSERT INTO pipeline_runs (pipeline, subject, state, started_by) VALUES "
                "('dummy', 'Mathematics', 'paused', 'ops-1')"
            )
            conn.execute(
                "INSERT INTO review_items (kind, subject, entity_type, entity_id, draft, "
                "submitted_by, created_at) VALUES ('dummy', 'Mathematics', 'x', 'x', '{}', 't', "
                "now() - interval '2 hours')"
            )
        after = api.get("/v1/ops/status", headers=ops).json()
        by_faculty = api.get("/v1/ops/status", headers=as_user(api, "faculty-1"))

    assert (before["breakers"], before["runs"], before["review_pending"]) == ([], {}, 0)
    assert before["review_oldest_seconds"] is None
    assert [b["state"] for b in after["breakers"]] == ["closed"]
    ((spent,),) = raw(database_url, "SELECT sum(cost_usd) FROM llm_calls")
    assert D(after["spent_today_usd"]) == spent
    assert D(after["spent_today_usd"]) > 0
    assert [(s["service"], D(s["spent_usd"])) for s in after["today_by_service"]] == [
        (after["service"], spent)
    ]
    assert D(after["daily_cap_usd"]) == 25
    assert (after["runs"], after["review_pending"]) == ({"paused": 1}, 1)
    assert 7190 < after["review_oldest_seconds"] < 7300
    assert by_faculty.status_code == 403


def test_the_daily_digest_logs_how_long_drafts_have_waited(
    api: TestClient, database_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    with api:
        with psycopg.connect(database_url, autocommit=True) as conn:
            conn.execute(
                "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES ('w', 'worker', 't')"
            )
            worker = as_user(api, "w")
            empty = api.post("/v1/ops/review-digest", headers=worker).json()
            conn.execute(
                "INSERT INTO review_items (kind, subject, entity_type, entity_id, draft, "
                "submitted_by, created_at) VALUES ('dummy', 'Mathematics', 'x', 'x', '{}', 't', "
                "now() - interval '5 days')"
            )
        with caplog.at_level(logging.INFO, "kshitij.events"):
            found = api.post("/v1/ops/review-digest", headers=worker).json()
        by_ops = api.post("/v1/ops/review-digest", headers=as_user(api, "ops-1")).status_code

    assert empty == {"pending": 0, "oldest_days": 0.0}
    assert found == {"pending": 1, "oldest_days": 5.0}
    events = [r.event for r in caplog.records if hasattr(r, "event")]
    assert {"name": "review_digest", **found} in events
    # The route's template and server time, for the latency metrics.
    timed = next(e for e in events if e["name"] == "request")
    assert (timed["route"], timed["status"]) == ("/v1/ops/review-digest", 200)
    assert timed["ms"] > 0
    assert by_ops == 403


def test_who_may_read_what(api: TestClient) -> None:
    with api:
        faculty, ops, admin = (as_user(api, u) for u in ("faculty-1", "ops-1", "admin-1"))
        codes = {
            "faculty cost": api.get("/v1/cost/summary", headers=faculty).status_code,
            "faculty decisions": api.get("/v1/decisions", headers=faculty).status_code,
            "faculty explain": api.get(
                "/v1/decisions/explain?entity=card:C1", headers=faculty
            ).status_code,
            "student decisions": api.get(
                "/v1/decisions", headers=as_user(api, "student-1")
            ).status_code,
            "ops per student": api.get("/v1/cost/by/student", headers=ops).status_code,
            "admin per student": api.get("/v1/cost/by/student", headers=admin).status_code,
        }

    assert codes == {
        "faculty cost": 403,
        "faculty decisions": 200,
        "faculty explain": 200,
        "student decisions": 403,
        "ops per student": 403,
        "admin per student": 200,
    }


@pytest.mark.parametrize(
    ("path", "status", "code"),
    [
        ("/v1/cost/by/colour", 422, "invalid_request"),
        ("/v1/cost/summary?from=2026-11-25&to=2026-11-01", 422, "invalid_query"),
        ("/v1/cost/summary?from=2024-01-01&to=2026-01-01", 422, "invalid_query"),
        ("/v1/cost/by/model?cursor=garbage!", 422, "invalid_query"),
        ("/v1/decisions/explain?entity=C1", 422, "invalid_query"),
        ("/v1/decisions?entity=C1", 422, "invalid_query"),
        ("/v1/cost/entity/concept/K1?cursor=garbage!", 422, "invalid_query"),
    ],
)
def test_bad_queries_are_problems(api: TestClient, path: str, status: int, code: str) -> None:
    with api:
        response = api.get(path, headers=as_user(api, "ops-1"))

    assert (response.status_code, response.json()["code"]) == (status, code), response.text


def test_decisions_and_explain_over_http(api: TestClient) -> None:
    with api:
        ops = as_user(api, "ops-1")
        api.post(
            "/v1/llm/generate",
            json={
                "task": "smoke",
                "prompt_version": "v1",
                "tier": "fill",
                "variables": {"a": "1", "b": "1"},
            },
            headers=ops,
        )
        listed = api.get("/v1/decisions?kind=budget_stop", headers=ops).json()
        explained = api.get("/v1/decisions/explain?entity=card:none", headers=ops).json()

    assert listed == {"decisions": [], "next_cursor": None}
    assert (explained["max_depth"], explained["cost_usd"], explained["decisions"]) == (10, "0", [])
