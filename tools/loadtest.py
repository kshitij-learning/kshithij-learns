"""Load test for the runtime path (B30 exit: p95 < 100 ms under load; baseline §4.2).

Simulated students, each signed in with a dev token, loop over a fixed mix of 6 practice
fetches, 3 answers (any option, so right and wrong, each updating the gap profile; B31) and
1 report read, with a short pause between requests. Latency is read
from the server's own Server-Timing header (server p95, as §4.2 states its budgets) and
also measured at the client. Samples from the warm-up are dropped.

    uv run python -m tools.loadtest --base http://localhost:8180 --keys .dev-auth \\
        --project local-dev --students 20 --seconds 120

The students `load-001` ... must exist (python -m kshitij.db.demo_seed student load-001).
Exits 1 if a server p95 is over its budget, or if any request failed.
"""

import argparse
import asyncio
import itertools
import json
import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from tools import dev_token

MIX = ["next"] * 6 + ["answer"] * 3 + ["report"]
PICK = random.Random(31)  # noqa: S311 - not security; any option, so wrong answers (and their gap updates) are in the mix
BUDGET_MS = {"next": 100.0, "answer": 150.0, "report": 100.0}  # §4.2


@dataclass
class Samples:
    server: dict[str, list[float]] = field(default_factory=lambda: {k: [] for k in BUDGET_MS})
    client: dict[str, list[float]] = field(default_factory=lambda: {k: [] for k in BUDGET_MS})
    errors: list[str] = field(default_factory=list)


def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(p / 100 * (len(ordered) - 1)))] if ordered else 0.0


def server_ms(response: httpx.Response) -> float:
    timing = response.headers.get("server-timing", "app;dur=nan")
    return float(timing.split("dur=")[1])


async def student(
    client: httpx.AsyncClient, token: str, concept: str, until: float, warm: float, out: Samples
) -> None:
    auth = {"Authorization": f"Bearer {token}"}
    question: dict[str, Any] | None = None
    answer_id: int | None = None
    keys = itertools.count()
    for kind in itertools.cycle(MIX):
        if time.monotonic() >= until:
            return
        if (kind == "answer" and question is None) or (kind == "report" and answer_id is None):
            kind = "next"
        if kind == "next":
            request = client.build_request(
                "GET", "/v1/practice/next", params={"concept_id": concept}, headers=auth
            )
        elif kind == "answer":
            assert question is not None  # noqa: S101 - set by an earlier fetch
            body = (
                {"numeric_answer": "0"}
                if question["question_type"] == "numeric"
                else {"option_label": PICK.choice(question["options"])["label"]}
            )
            headers = {**auth, "Idempotency-Key": f"{token[-12:]}-{next(keys)}-{time.time_ns()}"}
            request = client.build_request(
                "POST",
                "/v1/answers",
                json={"question_id": question["question_id"], **body},
                headers=headers,
            )
        else:
            request = client.build_request("GET", f"/v1/reports/{answer_id}", headers=auth)
        started = time.perf_counter()
        response = await client.send(request)
        elapsed = (time.perf_counter() - started) * 1000
        if response.status_code >= 300:
            out.errors.append(f"{kind} {response.status_code} {response.text[:200]}")
        elif kind == "next":
            question = response.json()["question"]
        elif kind == "answer":
            answer_id = response.json()["answer_id"]
        if time.monotonic() >= warm:
            out.server[kind].append(server_ms(response))
            out.client[kind].append(elapsed)
        await asyncio.sleep(0.1)


async def run(
    args: argparse.Namespace, transport: httpx.AsyncBaseTransport | None = None
) -> Samples:
    tokens = [
        dev_token.mint(args.keys, f"load-{i:03d}", args.project)
        for i in range(1, args.students + 1)
    ]
    samples = Samples()
    start = time.monotonic()
    limits = httpx.Limits(max_connections=args.students)
    async with httpx.AsyncClient(
        base_url=args.base, timeout=10, limits=limits, transport=transport
    ) as client:
        await asyncio.gather(
            *(
                student(client, t, args.concept, start + args.seconds, start + args.warmup, samples)
                for t in tokens
            )
        )
    return samples


def report(samples: Samples, seconds: float) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for kind, budget in BUDGET_MS.items():
        server, client = samples.server[kind], samples.client[kind]
        summary[kind] = {
            "requests": len(server),
            "server_ms": {f"p{p}": round(percentile(server, p), 1) for p in (50, 95, 99)},
            "client_ms": {f"p{p}": round(percentile(client, p), 1) for p in (50, 95, 99)},
            "budget_p95_ms": budget,
            "within_budget": bool(server) and percentile(server, 95) < budget,
        }
    total = sum(len(v) for v in samples.server.values())
    summary["throughput_rps"] = round(total / seconds, 1)
    summary["errors"] = len(samples.errors)
    return summary


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - run against a live API
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--keys", type=Path, required=True)
    parser.add_argument("--project", default="local-dev")
    parser.add_argument("--concept", default="FIX.MAT.FUNC")
    parser.add_argument("--students", type=int, default=20)
    parser.add_argument("--seconds", type=float, default=120)
    parser.add_argument("--warmup", type=float, default=5)
    args = parser.parse_args(argv)
    samples = asyncio.run(run(args))
    summary = report(samples, args.seconds - args.warmup)
    print(json.dumps(summary, indent=2))
    for error in samples.errors[:5]:
        print("error:", error)
    ok = not samples.errors and all(summary[k]["within_budget"] for k in BUDGET_MS)
    return 0 if ok else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
