"""The ledger and the endpoint against a real Postgres, with the 0006 price seed."""

import datetime
from collections.abc import AsyncIterator
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg_pool import AsyncConnectionPool

from kshitij.db import migrate
from kshitij.llm.fake import FakeProvider, json_response
from kshitij.llm.gateway import Call, Gateway
from kshitij.llm.ledger import CallRecord, Ledger, Pool
from kshitij.llm.prompts import Prompt, load_prompt
from kshitij.llm.routing import load_routing
from kshitij.llm.types import PriceMissing, PromptError, ProviderResponse
from kshitij.main import create_app
from tests.kernel.conftest import make_settings
from tools import dev_token

D = Decimal


@pytest.fixture
async def pool(database_url: str) -> AsyncIterator[Pool]:
    migrate.main(["upgrade", "head"])
    async with AsyncConnectionPool(database_url, min_size=1, max_size=2, open=False) as p:
        yield p


@pytest.mark.parametrize(
    ("model", "location", "day", "rates"),
    [
        ("gemini-3.8-flash", "us-central1", "2026-12-31", (D("0.825"), D("4.125"), D("0.0825"))),
        ("gemini-3.8-flash", "us-central1", "2027-01-01", (D("1.65"), D("8.25"), D("0.165"))),
        ("gemini-3.8-flash", "global", "2026-12-31", (D("0.75"), D("3.75"), D("0.075"))),
        ("gemini-4-argon", "global", "2026-11-30", (D("2.00"), D("10.00"), D("0.10"))),
        ("gemini-4-argon", "global", "2026-12-01", (D("4.00"), D("20.00"), D("0.20"))),
        ("gemini-3.5-flash-lite", "us-central1", "2027-06-01", (D("0.33"), D("2.75"), D("0.033"))),
    ],
)
async def test_the_seeded_price_in_force_on_each_side_of_a_change(
    pool: Pool, model: str, location: str, day: str, rates: tuple[Decimal, ...]
) -> None:
    price = await Ledger(pool).price(model, location, datetime.date.fromisoformat(day))

    assert (price.input_per_mtok, price.output_per_mtok, price.cached_per_mtok) == rates


@pytest.mark.parametrize(
    ("model", "day"), [("gemini-4-neon", "2026-12-01"), ("gemini-3.8-flash", "2026-11-21")]
)
async def test_no_price_means_no_call(pool: Pool, model: str, day: str) -> None:
    with pytest.raises(PriceMissing):
        await Ledger(pool).price(model, "global", datetime.date.fromisoformat(day))


async def test_prompts_register_once_and_cannot_change(pool: Pool) -> None:
    ledger = Ledger(pool)
    prompt = load_prompt("smoke", "v1")
    await ledger.register_prompt(prompt)
    await ledger.register_prompt(prompt)

    changed = Prompt(prompt.task, prompt.version, prompt.template + "!", "f" * 64)
    with pytest.raises(PromptError, match="changed after registration"):
        await ledger.register_prompt(changed)


async def test_records_feed_the_budget_totals(pool: Pool, database_url: str) -> None:
    ledger = Ledger(pool)
    await ledger.register_prompt(load_prompt("smoke", "v1"))
    price = await ledger.price("gemini-3.8-flash", "global", datetime.date(2026, 12, 1))
    spend = ProviderResponse("{}", "STOP", 1_000_000, 0, 0, 0)  # $0.75 at the global rate

    def record(service: str, run_id: str | None) -> CallRecord:
        return CallRecord(
            service,
            "smoke",
            "v1",
            "reason",
            "gemini-3.8-flash",
            "global",
            1,
            "ok",
            run_id=run_id,
            response=spend,
            price=price,
        )

    first = await ledger.record(record("api-studio", "run-1"))
    await ledger.record(record("api-studio", "run-2"))
    await ledger.record(record("api-chat", "run-1"))
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute(
            "UPDATE llm_calls SET created_at = now() - interval '2 days' WHERE call_id = %s",
            (first,),
        )

    today = datetime.datetime.now(datetime.UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    assert await ledger.spent("api-studio", "run-1", today) == (D("0.75"), D("1.50"))
    assert await ledger.spent("api-studio", None, today) == (D("0.75"), D(0))


async def test_results_are_cached_once(pool: Pool) -> None:
    ledger = Ledger(pool)
    await ledger.register_prompt(load_prompt("smoke", "v1"))
    call_id = await ledger.record(CallRecord("s", "smoke", "v1", "reason", "m", "global", 1, "ok"))

    assert await ledger.cached("k") is None
    await ledger.store_result("k", call_id, '{"answer": 5}', {"answer": 5})
    await ledger.store_result("k", call_id, "later", None)  # first write wins

    hit = await ledger.cached("k")
    assert hit is not None
    assert (hit.call_id, hit.text, hit.data) == (call_id, '{"answer": 5}', {"answer": 5})


async def test_the_gateway_writes_priced_rows_to_postgres(pool: Pool, database_url: str) -> None:
    provider = FakeProvider(
        lambda _: json_response({"answer": 5}, input_tokens=1000, output_tokens=200)
    )
    gateway = Gateway(
        provider, Ledger(pool), load_routing(), "api-studio", D(25), ("us-central1", "global")
    )
    call = Call("smoke", "v1", "reason", {"a": "2", "b": "3"}, schema={"type": "object"})

    first = await gateway.generate(call)
    again = await gateway.generate(call)

    with psycopg.connect(database_url) as conn:
        rows = conn.execute(
            "SELECT status, location, cost_usd, price_id IS NOT NULL FROM llm_calls "
            "ORDER BY created_at"
        ).fetchall()
    assert rows == [
        ("ok", "us-central1", first.cost_usd, True),
        ("cache_hit", "us-central1", 0, False),
    ]
    assert again.cached


# --- the endpoint ----------------------------------------------------------------------------


@pytest.fixture
def api(database_url: str, tmp_path: Path) -> TestClient:
    migrate.main(["upgrade", "head"])
    dev_token.init(tmp_path)
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute(
            "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES "
            "('ops-1', 'ops', 'test'), ('student-1', 'student', 'test')"
        )
    settings = make_settings(tmp_path, database_url=database_url, llm_daily_cap_usd="0.00001")
    client = TestClient(create_app(settings))
    client.headers["X-Keys"] = str(tmp_path)
    return client


def as_user(client: TestClient, uid: str) -> dict[str, str]:
    minted = dev_token.mint(Path(client.headers["X-Keys"]), uid, "test-project")
    return {"Authorization": f"Bearer {minted}"}


BODY = {"task": "smoke", "prompt_version": "v1", "tier": "fill", "variables": {"a": "2", "b": "3"}}


def test_ops_can_generate_through_the_api(api: TestClient) -> None:
    with api:
        response = api.post("/v1/llm/generate", json=BODY, headers=as_user(api, "ops-1"))

    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["model"], body["text"], body["cached"]) == (
        "gemini-3.5-flash-lite",
        "This is a fake model response.",
        False,
    )


def test_students_cannot_call_the_model_directly(api: TestClient) -> None:
    with api:
        response = api.post("/v1/llm/generate", json=BODY, headers=as_user(api, "student-1"))

    assert (response.status_code, response.json()["code"]) == (403, "forbidden")


def test_gateway_failures_come_back_as_problems(api: TestClient) -> None:
    with api:
        api.post("/v1/llm/generate", json=BODY, headers=as_user(api, "ops-1"))
        unknown = api.post(
            "/v1/llm/generate", json={**BODY, "task": "nothing"}, headers=as_user(api, "ops-1")
        )
        over = api.post(
            "/v1/llm/generate",
            json={**BODY, "variables": {"a": "9", "b": "9"}},
            headers=as_user(api, "ops-1"),
        )

    assert (unknown.status_code, unknown.json()["code"]) == (422, "invalid_prompt")
    # one canned Flash-Lite call costs about $0.00003, past a $0.00001 daily cap
    assert (over.status_code, over.json()["code"]) == (402, "budget_exceeded"), over.text
