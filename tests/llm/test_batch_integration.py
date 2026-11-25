"""Batch API jobs end to end against a real Postgres and the fake provider (B04b): the state
machine, the reservation, collection at batch rates, resubmission of failures, the result
cache, and the HTTP endpoints."""

import datetime
from collections.abc import AsyncIterator
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg_pool import AsyncConnectionPool

from kshitij.db import migrate
from kshitij.llm.batch import MAX_ITEMS, Batches, BatchItem
from kshitij.llm.fake import FakeProvider, json_response
from kshitij.llm.gateway import Gateway
from kshitij.llm.ledger import Ledger, Pool
from kshitij.llm.routing import load_routing
from kshitij.llm.types import (
    BatchInvalid,
    BatchNotFound,
    BudgetExceeded,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
)
from kshitij.main import create_app
from tests.kernel.conftest import make_settings
from tools import dev_token

D = Decimal
SUM = {
    "type": "object",
    "properties": {"answer": {"type": "integer"}},
    "required": ["answer"],
}


def adder(request: ProviderRequest) -> ProviderResponse:
    """Answers the smoke prompt correctly, so each item's result shows it was its own."""
    words = request.prompt.split("Add ", 1)[1].split(".")[0].split(" and ")
    return json_response({"answer": int(words[0]) + int(words[1])}, input_tokens=1000)


def items(*pairs: tuple[int, int]) -> list[BatchItem]:
    return [BatchItem(f"q{a}-{b}", {"a": str(a), "b": str(b)}) for a, b in pairs]


@pytest.fixture
async def pool(database_url: str) -> AsyncIterator[Pool]:
    migrate.main(["upgrade", "head"])
    async with AsyncConnectionPool(database_url, min_size=1, max_size=4, open=False) as p:
        yield p


class Rig:
    def __init__(self, pool: Pool, cap: str = "25") -> None:
        self.provider = FakeProvider(adder)
        self.gateway = Gateway(
            self.provider,
            Ledger(pool),
            load_routing(),
            "api-studio",
            D(cap),
            ("global", None),
            today=lambda: datetime.datetime(2026, 11, 25, 12, tzinfo=datetime.UTC),
        )
        self.provider.now = self.gateway.today
        self.batches = Batches(self.gateway, pool)

    async def submit(self, *pairs: tuple[int, int], **kwargs: object) -> UUID:
        view = await self.batches.submit(
            "smoke",
            "v1",
            "fill",
            items(*pairs),
            SUM,
            **kwargs,  # type: ignore[arg-type]
        )
        return view.batch_id

    async def finish(self, batch_id: UUID) -> None:
        for _ in range(5):
            view = await self.batches.refresh(batch_id)
            if view.collected:
                return
        raise AssertionError("batch never finished")


def rows(database_url: str, sql: str, *args: object) -> list[tuple[object, ...]]:
    with psycopg.connect(database_url) as conn:
        return conn.execute(sql, args).fetchall()


async def test_a_job_runs_through_its_states_and_is_costed_at_batch_rates(
    pool: Pool, database_url: str
) -> None:
    rig = Rig(pool)
    batch_id = await rig.submit((2, 3), (4, 5))

    submitted = await rig.batches.view(batch_id)
    assert (submitted.state, submitted.collected, submitted.counts) == (
        "queued",
        False,
        {"pending": 2},
    )
    assert submitted.reserved_usd > 0
    day, _ = await rig.gateway.ledger.spent(
        "api-studio", None, datetime.datetime(2026, 11, 25, tzinfo=datetime.UTC)
    )
    assert day == submitted.reserved_usd  # held against the budget while open

    running = await rig.batches.refresh(batch_id)
    assert (running.state, running.collected) == ("running", False)
    done = await rig.batches.refresh(batch_id)

    assert (done.state, done.collected, done.reserved_usd) == ("succeeded", True, D(0))
    assert [(i.key, i.status, i.data) for i in done.items] == [
        ("q2-3", "ok", {"answer": 5}),
        ("q4-5", "ok", {"answer": 9}),
    ]
    # Flash-Lite batch on global: 1000 in at $0.15, 20 out at $1.25, per item
    per_item = (1000 * D("0.15") + 20 * D("1.25")) / 1_000_000
    assert done.cost_usd == 2 * per_item
    assert rows(
        database_url, "SELECT DISTINCT mode, status FROM llm_calls WHERE batch_id = %s", batch_id
    ) == [("batch", "ok")]
    assert await rig.batches.refresh(batch_id) == done  # collected jobs are not polled again
    assert rig.provider.jobs["fake-batch-1"].polls == 2


async def test_items_already_answered_are_never_sent_again(pool: Pool) -> None:
    rig = Rig(pool)
    first = await rig.submit((2, 3))
    await rig.finish(first)

    again = await rig.batches.view(await rig.submit((2, 3)))

    assert (again.state, again.collected, again.cost_usd) == ("succeeded", True, D(0))
    assert [(i.status, i.data) for i in again.items] == [("cache_hit", {"answer": 5})]
    assert len(rig.provider.jobs) == 1


async def test_a_job_whose_worst_case_crosses_the_cap_is_never_sent(
    pool: Pool, database_url: str
) -> None:
    rig = Rig(pool, cap="0.005")  # one Flash-Lite item can cost up to about $0.0051

    with pytest.raises(BudgetExceeded):
        await rig.submit((2, 3))

    assert rig.provider.jobs == {}
    assert rows(database_url, "SELECT status, mode FROM llm_calls") == [("budget_stop", "batch")]
    assert rows(database_url, "SELECT count(*) FROM llm_batches") == [(0,)]


async def test_a_run_cap_is_checked_with_open_reservations(pool: Pool) -> None:
    rig = Rig(pool)
    await rig.submit((2, 3), run_id="r1", run_cap_usd=D("0.008"))

    with pytest.raises(BudgetExceeded, match="run r1"):
        await rig.submit((4, 5), run_id="r1", run_cap_usd=D("0.008"))


async def test_failed_items_are_resubmitted_once_and_then_left_to_the_caller(
    pool: Pool, database_url: str
) -> None:
    rig = Rig(pool)
    rig.provider.script = lambda r: (
        (_ for _ in ()).throw(ProviderError(503, True, "overloaded"))
        if "Add 9" in r.prompt
        else adder(r)
    )
    parent = await rig.submit((2, 3), (4, 5), (9, 9))
    rig.provider.jobs["fake-batch-1"].lost = {"i1"}  # the provider also drops one result
    await rig.finish(parent)

    first = await rig.batches.view(parent)
    assert {i.key: i.status for i in first.items} == {
        "q2-3": "ok",
        "q4-5": "resubmitted",
        "q9-9": "resubmitted",
    }
    assert first.child_batch_id is not None
    child = first.child_batch_id

    await rig.finish(child)
    second = await rig.batches.view(child)
    assert second.parent_batch_id == parent
    assert {i.key: (i.status, i.data) for i in second.items} == {
        "q4-5": ("ok", {"answer": 9}),
        "q9-9": ("error", None),
    }
    assert second.child_batch_id is None  # only one resubmission
    assert "overloaded" in (second.items[1].error or "")
    assert rows(database_url, "SELECT count(*) FROM llm_batches") == [(2,)]


async def test_permanent_errors_and_bad_output_are_not_resubmitted(pool: Pool) -> None:
    rig = Rig(pool)

    def script(request: ProviderRequest) -> ProviderResponse:
        if "Add 1 " in request.prompt:
            raise ProviderError(400, False, "bad request")
        if "Add 2 " in request.prompt:
            return ProviderResponse("not json", "STOP", 10, 0, 2, 0)
        if "Add 3 " in request.prompt:
            return ProviderResponse("", "SAFETY", 10, 0, 0, 0)
        return ProviderResponse('{"answer": 1', "MAX_TOKENS", 10, 0, 4096, 0)

    rig.provider.script = script
    batch_id = await rig.submit((1, 1), (2, 2), (3, 3), (4, 4))
    await rig.finish(batch_id)

    view = await rig.batches.view(batch_id)
    assert {i.key: i.status for i in view.items} == {
        "q1-1": "error",
        "q2-2": "schema_invalid",
        "q3-3": "blocked",
        "q4-4": "truncated",
    }
    assert view.child_batch_id is None


@pytest.mark.parametrize("final", ["failed", "expired", "cancelled", "partially_succeeded"])
async def test_a_job_that_ends_badly_still_collects_what_it_has(pool: Pool, final: str) -> None:
    rig = Rig(pool)
    rig.provider.batch_final_state = final  # type: ignore[assignment]
    rig.provider.lose_labels = {"i0"}
    batch_id = await rig.submit((2, 3), (4, 5))
    await rig.finish(batch_id)

    view = await rig.batches.view(batch_id)
    assert view.state == final
    assert {i.key: i.status for i in view.items} == {"q2-3": "resubmitted", "q4-5": "ok"}


async def test_a_submission_the_provider_refuses_releases_its_reservation(
    pool: Pool, database_url: str
) -> None:
    rig = Rig(pool)

    async def refuse(*_: object) -> str:
        raise ProviderError(403, False, "billing")

    rig.provider.submit_batch = refuse  # type: ignore[method-assign,assignment]

    with pytest.raises(ProviderError, match="billing"):
        await rig.submit((2, 3))

    assert rows(
        database_url, "SELECT state, reserved_usd, collected_at IS NOT NULL, error FROM llm_batches"
    ) == [("failed", 0, True, "billing")]


async def test_a_refused_resubmission_leaves_items_failed_with_the_reason(
    pool: Pool, database_url: str
) -> None:
    rig = Rig(pool)
    rig.provider.lose_labels = {"i0"}
    batch_id = await rig.submit((2, 3))
    rig.gateway.daily_cap_usd = D("0.000001")  # the child job would cross the cap
    await rig.finish(batch_id)

    view = await rig.batches.view(batch_id)
    assert [i.status for i in view.items] == ["error"]
    assert view.child_batch_id is None
    assert str(rows(database_url, "SELECT error FROM llm_batches")[0][0]).startswith(
        "resubmission refused"
    )


@pytest.mark.parametrize(
    ("batch", "error"),
    [([], "1 to"), (items((2, 3), (2, 3)), "unique")],
)
async def test_malformed_batches_are_refused(
    pool: Pool, batch: list[BatchItem], error: str
) -> None:
    with pytest.raises(BatchInvalid, match=error):
        await Rig(pool).batches.submit("smoke", "v1", "fill", batch)


async def test_too_many_items_are_refused(pool: Pool) -> None:
    many = [BatchItem(str(n), {"a": "1", "b": "1"}) for n in range(MAX_ITEMS + 1)]

    with pytest.raises(BatchInvalid):
        await Rig(pool).batches.submit("smoke", "v1", "fill", many)


async def test_batches_belong_to_their_service(pool: Pool) -> None:
    rig = Rig(pool)
    batch_id = await rig.submit((2, 3))
    other = Rig(pool)
    other.gateway.service = "api-chat"

    with pytest.raises(BatchNotFound):
        await other.batches.refresh(batch_id)
    with pytest.raises(BatchNotFound):
        await rig.batches.view(uuid4())


async def test_the_seeded_batch_and_storage_prices(pool: Pool) -> None:
    ledger = Ledger(pool)
    on = datetime.date(2026, 11, 25)

    lite = await ledger.price("gemini-3.5-flash-lite", "global", on, "batch")
    argon = await ledger.price("gemini-4-argon", "global", datetime.date(2026, 12, 1), "batch")
    live = await ledger.price("gemini-3.8-flash", "global", on)
    argon_live = await ledger.price("gemini-4-argon", "global", on)

    assert (lite.input_per_mtok, lite.output_per_mtok, lite.cached_per_mtok) == (
        D("0.15"),
        D("1.25"),
        D("0.015"),
    )
    assert (argon.input_per_mtok, argon.output_per_mtok) == (D("2.00"), D("10.00"))
    assert (live.cache_storage_per_mtok_hour, argon_live.cache_storage_per_mtok_hour) == (
        D("1.00"),
        None,
    )


async def test_cache_rows_land_in_postgres(pool: Pool, database_url: str) -> None:
    rig = Rig(pool)
    table = "\n".join(f"item-{n:04d}: {n:04d}" for n in range(1500))
    cache = await rig.gateway.create_cache("cache_smoke", "v1", "fill", {"table": table})
    await rig.gateway.extend_cache(cache, 7200)
    await rig.gateway.delete_cache(cache)

    assert rows(database_url, "SELECT status FROM llm_calls ORDER BY created_at") == [
        ("cache_create",),
        ("cache_extend",),
    ]
    assert rows(
        database_url,
        "SELECT tokens = %s, deleted_at IS NOT NULL FROM llm_context_caches",
        cache.tokens,
    ) == [(True, True)]


# --- the endpoints ---------------------------------------------------------------------------


@pytest.fixture
def api(database_url: str, tmp_path: Path) -> TestClient:
    migrate.main(["upgrade", "head"])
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


BODY: dict[str, Any] = {
    "task": "smoke",
    "prompt_version": "v1",
    "tier": "fill",
    "items": [{"key": "q1", "variables": {"a": "2", "b": "3"}}],
}


def test_ops_submit_and_poll_a_batch_over_http(api: TestClient) -> None:
    with api:
        ops = as_user(api, "ops-1")
        submitted = api.post("/v1/llm/batches", json=BODY, headers=ops)
        batch_id = submitted.json()["batch_id"]
        polls = [api.get(f"/v1/llm/batches/{batch_id}", headers=ops).json() for _ in range(2)]

    assert submitted.status_code == 202, submitted.text
    assert submitted.json()["state"] == "queued"
    assert [p["state"] for p in polls] == ["running", "succeeded"]
    assert polls[1]["collected"] is True
    assert polls[1]["items"][0]["text"] == "This is a fake model response."


def test_batch_errors_over_http(api: TestClient) -> None:
    with api:
        ops = as_user(api, "ops-1")
        student = api.post("/v1/llm/batches", json=BODY, headers=as_user(api, "student-1"))
        missing = api.get(f"/v1/llm/batches/{uuid4()}", headers=ops)
        duplicate = api.post(
            "/v1/llm/batches",
            json={**BODY, "items": [*BODY["items"], *BODY["items"]]},
            headers=ops,
        )
        unknown = api.post("/v1/llm/batches", json={**BODY, "task": "nothing"}, headers=ops)

    assert (student.status_code, student.json()["code"]) == (403, "forbidden")
    assert (missing.status_code, missing.json()["code"]) == (404, "not_found")
    assert (duplicate.status_code, duplicate.json()["code"]) == (422, "invalid_batch")
    assert (unknown.status_code, unknown.json()["code"]) == (422, "invalid_prompt")
