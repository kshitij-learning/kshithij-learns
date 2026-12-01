"""The load-test driver (B30) against a fake API: the mix, the warm-up cut, the summary."""

import argparse
import json
import time
from pathlib import Path

import httpx

from tools import dev_token, loadtest


def fake_api(status: int = 200) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        headers = {"server-timing": "app;dur=12.5"}
        if request.url.path == "/v1/practice/next":
            question = {"question_id": "Q", "question_type": "MCQ", "options": [{"label": "A"}]}
            return httpx.Response(status, json={"question": question}, headers=headers)
        if request.url.path == "/v1/answers":
            assert json.loads(request.content)["option_label"] == "A"
            return httpx.Response(201, json={"answer_id": 7}, headers=headers)
        assert request.url.path == "/v1/reports/7"
        return httpx.Response(200, json={}, headers=headers)

    return httpx.MockTransport(handle)


async def test_students_run_the_mix_and_the_summary_reports_percentiles(
    tmp_path: Path,
) -> None:
    dev_token.init(tmp_path)
    args = argparse.Namespace(
        keys=tmp_path,
        project="p",
        students=2,
        base="http://api",
        concept="C",
        seconds=1.5,
        warmup=0,
    )
    samples = await loadtest.run(args, fake_api())

    summary = loadtest.report(samples, 1.5)
    assert samples.errors == []
    assert summary["next"]["requests"] > summary["answer"]["requests"] > 0
    assert summary["report"]["server_ms"]["p95"] == 12.5
    assert all(summary[k]["within_budget"] for k in loadtest.BUDGET_MS)


async def test_failures_are_counted_and_samples_before_the_warmup_dropped() -> None:
    samples = loadtest.Samples()
    async with httpx.AsyncClient(transport=fake_api(503), base_url="http://api") as client:
        await loadtest.student(client, "token-abc", "C", until=0, warm=0, out=samples)
        now = time.monotonic()
        await loadtest.student(
            client, "token-abc", "C", until=now + 0.25, warm=now + 60, out=samples
        )

    assert samples.errors
    assert samples.errors[0].startswith("next 503")
    assert loadtest.report(samples, 1)["next"]["requests"] == 0


def test_percentiles() -> None:
    assert loadtest.percentile([], 95) == 0.0
    assert loadtest.percentile([float(i) for i in range(1, 101)], 95) == 95.0
