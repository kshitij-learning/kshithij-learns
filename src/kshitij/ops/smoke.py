"""Post-deploy smoke test and the B09 exit demo, run as the `kshitij-smoke` Cloud Run job.

The job runs as the smoke service account and signs in with that account's own Google-signed
ID token from the metadata server, so nobody outside the project has to act as it (the
organization's domain policy forbids that; baseline v0.14).

    python -m kshitij.ops.smoke smoke   health, readiness, and the account's roles
    python -m kshitij.ops.smoke demo    lock the dummy manifest, start the dummy run through
                                        Cloud Tasks, and wait until it succeeds

API_URL names the API. Each line printed is JSON, so the job's log reads as a transcript.
"""

import argparse
import json
import os
import sys
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

Call = Callable[[str, str, dict[str, Any] | None, dict[str, str]], "Reply"]


@dataclass(frozen=True)
class Reply:
    status: int
    body: Any
    headers: dict[str, str]


class SmokeFailed(RuntimeError):
    pass


def say(step: str, **fields: Any) -> None:
    print(json.dumps({"step": step, **fields}, default=str), flush=True)


def expect(reply: Reply, status: int, step: str) -> Any:
    say(step, status=reply.status, body=reply.body, traceparent=reply.headers.get("traceparent"))
    if reply.status != status:
        raise SmokeFailed(f"{step}: expected {status}, got {reply.status}")
    return reply.body


def smoke(call: Call, auth: dict[str, str]) -> None:
    # /healthz is reserved by Cloud Run's front end on run.app URLs (it answers 404 there), so
    # only the startup probe, inside the instance, uses it. Readiness implies liveness.
    expect(call("GET", "/readyz", None, {}), 200, "readyz")
    me = expect(call("GET", "/v1/me", None, auth), 200, "me")
    if not {"ops", "admin"} <= set(me["roles"]):
        raise SmokeFailed(f"the smoke account lacks ops and admin: {me['roles']}")


def demo(call: Call, auth: dict[str, str], timeout: float = 300, poll: float = 2) -> dict[str, Any]:
    smoke(call, auth)
    expect(call("POST", "/v1/manifest/lock", {"subject": "Mathematics"}, auth), 200, "lock")
    keyed = {**auth, "Idempotency-Key": f"b09-demo-{uuid.uuid4().hex[:8]}"}
    run = expect(
        call("POST", "/v1/runs", {"pipeline": "dummy", "subject": "Mathematics"}, keyed),
        201,
        "start run",
    )
    deadline = time.monotonic() + timeout
    while run["state"] not in ("succeeded", "failed", "blocked", "budget_hold"):
        if time.monotonic() > deadline:
            raise SmokeFailed(f"run {run['run_id']} still {run['state']} after {timeout}s")
        time.sleep(poll)
        run = call("GET", f"/v1/runs/{run['run_id']}", None, auth).body
    say("run finished", run=run)
    if run["state"] != "succeeded":
        raise SmokeFailed(f"run {run['run_id']} ended {run['state']}")
    return dict(run)


def http(base: str) -> Call:  # pragma: no cover - exercised live by the job
    import requests

    session = requests.Session()

    def call(method: str, path: str, body: dict[str, Any] | None, headers: dict[str, str]) -> Reply:
        response = session.request(method, base + path, json=body, headers=headers, timeout=30)
        try:
            payload: Any = response.json()
        except ValueError:
            payload = response.text
        return Reply(response.status_code, payload, dict(response.headers))

    return call


def id_token(audience: str) -> str:  # pragma: no cover - needs the metadata server
    import google.auth.transport.requests
    import google.oauth2.id_token

    token: str = google.oauth2.id_token.fetch_id_token(  # type: ignore[no-untyped-call]
        google.auth.transport.requests.Request(), audience
    )
    return token


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - the job's entry point
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["smoke", "demo"])
    args = parser.parse_args(argv)
    base = os.environ["API_URL"].rstrip("/")
    auth = {"Authorization": f"Bearer {id_token(base)}"}
    try:
        (smoke if args.command == "smoke" else demo)(http(base), auth)
    except SmokeFailed as exc:
        say("failed", reason=str(exc))
        return 1
    say(f"{args.command}: ok")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
