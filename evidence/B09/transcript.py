"""B09 demo: print a kshitij-smoke job execution's log as a transcript, then find the run's
trace in Cloud Trace and count its spans by service. Tokens come from gcloud and are never
printed."""

import json
import subprocess
import sys
import time
from collections import Counter

import requests

PROJECT = "project-a1336d01-6a53-4475-bb5"


def gcloud(*args: str) -> str:
    # Fixed arguments built here, run with the operator's own gcloud.
    command = ["gcloud", *args]
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout  # noqa: S603


def steps(execution: str) -> list[dict[str, object]]:
    log_filter = (
        'resource.type="cloud_run_job" AND jsonPayload.step:* AND '
        f'labels."run.googleapis.com/execution_name"="{execution}"'
    )
    for _ in range(30):  # log entries arrive a few seconds after the job ends
        out = gcloud(
            "logging",
            "read",
            log_filter,
            f"--project={PROJECT}",
            "--order=asc",
            "--limit=50",
            "--format=json",
        )
        found = [entry["jsonPayload"] for entry in json.loads(out)]
        if any(s["step"].endswith(": ok") or s["step"] == "failed" for s in found):
            return found
        time.sleep(5)
    raise SystemExit(f"no complete log for {execution}")


def trace(trace_id: str) -> list[dict[str, object]]:
    token = gcloud("auth", "print-access-token").strip()
    url = f"https://cloudtrace.googleapis.com/v1/projects/{PROJECT}/traces/{trace_id}"
    headers = {"Authorization": f"Bearer {token}", "x-goog-user-project": PROJECT}
    spans: list[dict[str, object]] = []
    for _ in range(40):  # request-billed instances export queued spans a little later
        reply = requests.get(url, headers=headers, timeout=30)
        if reply.ok:
            spans = reply.json().get("spans", [])
            if sum(str(s["name"]).startswith("POST /v1/steps/") for s in spans) >= 9:
                return spans
        time.sleep(15)
    return spans


def main(execution: str) -> int:
    start = None
    for step in steps(execution):
        name = step["step"]
        body = step.get("body") or step.get("run")
        if name == "run finished" and isinstance(body, dict):
            body = {k: body[k] for k in ("run_id", "state", "steps", "attention")}
        shown = json.dumps(body, default=str)[:300] if body else ""
        print(f"{name}: {step.get('status', '')} {shown}")
        if name == "start run":
            start = str(step["traceparent"]).split("-")[1]
    if start is None:
        return 1
    spans = trace(start)
    names = Counter(str(s["name"]) for s in spans)
    print(f"trace {start}: {len(spans)} spans")
    print(f"  API   POST /v1/runs: {names['POST /v1/runs']}")
    print(
        f"  worker POST /v1/steps/{{step_id}}/execute: {names['POST /v1/steps/{step_id}/execute']}"
    )
    statements = ("SELECT", "INSERT", "UPDATE", "DELETE", "BEGIN", "COMMIT", "WITH")
    database = sum(n for k, n in names.items() if k.split(" ")[0] in statements)
    print(f"  database statements: {database}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
