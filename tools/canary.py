"""Release an image to Cloud Run gradually, and take it back if it fails (baseline §14; B50).

    uv run python -m tools.canary --project P --region R --image IMAGE \\
        --smoke-env API_TARGET=kshitij-api --smoke-env CHAT_TARGET=kshitij-chat \\
        kshitij-api kshitij-worker kshitij-chat

1. Each service gets the new revision with no traffic, at its own `candidate` address.
2. The smoke job runs against those addresses.
3. The new revisions take 10% of traffic, then 100%. After each step the tool waits, then reads
   the new revisions' answers from Cloud Monitoring.
4. If the smoke test fails, or the errors burn the 99.9% availability target too fast (§10),
   or anything else goes wrong, every service goes back to the revision it had, and the tool
   exits 1. The database is not touched: migrations run before this and stay (forward-only).

With little traffic the counts prove little, so the smoke job runs again at each step and the
tool prints how many requests each decision rested on.
"""

import argparse
import json
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

TAG = "candidate"
STEPS = (10, 100)
# §10's fast burn: 14.4 times the 0.1% of failures that 99.9% availability allows. One failed
# request among a handful is not a trend, so it takes three.
MAX_ERROR_RATIO = 14.4 * 0.001
MIN_ERRORS = 3
WATCH_S = 600  # Cloud Monitoring shows a request up to about four minutes after it is served

Gcloud = Callable[[list[str]], str]
Counts = Callable[[str, datetime], dict[str, int]]  # revision, since -> requests by class


class RolloutFailed(RuntimeError):
    pass


def say(text: str) -> None:
    print(text, flush=True)


@dataclass
class Rollout:
    gcloud: Gcloud
    counts: Counts
    services: list[str]
    image: str
    smoke_env: dict[str, str]  # the smoke job's variable -> the service it names
    sleep: Callable[[float], None] = time.sleep
    now: Callable[[], datetime] = lambda: datetime.now(UTC)
    before: dict[str, str] = field(default_factory=dict)
    after: dict[str, str] = field(default_factory=dict)
    urls: dict[str, str] = field(default_factory=dict)  # each candidate's own address

    def traffic(self, service: str) -> dict[str, Any]:
        out = self.gcloud(["run", "services", "describe", service, "--format=json(status)"])
        status: dict[str, Any] = json.loads(out)["status"]
        return status

    def run(self) -> None:
        for service in self.services:
            serving = [t for t in self.traffic(service)["traffic"] if t.get("percent")]
            if len(serving) != 1:
                raise RolloutFailed(f"{service} is split between revisions: finish that first")
            self.before[service] = serving[0]["revisionName"]
        try:
            for service in self.services:
                self.deploy(service)
            self.smoke()
            for percent in STEPS:
                self.shift(self.after, percent)
                self.watch(percent)
        except BaseException:
            self.roll_back()
            raise

    def deploy(self, service: str) -> None:
        self.gcloud(
            ["run", "deploy", service, f"--image={self.image}", "--no-traffic", f"--tag={TAG}"]
        )
        tagged = next(t for t in self.traffic(service)["traffic"] if t.get("tag") == TAG)
        self.after[service] = tagged["revisionName"]
        self.urls[service] = tagged["url"]
        say(f"{service}: {self.before[service]} serving, {self.after[service]} ready")

    def smoke(self) -> None:
        """The smoke job, sent to the candidates instead of the services' usual addresses."""
        env = {name: self.urls[service] for name, service in self.smoke_env.items()}
        values = ",".join(f"{k}={v}" for k, v in env.items())
        self.gcloud(["run", "jobs", "execute", "kshitij-smoke", "--wait",
                     f"--update-env-vars={values}"])  # fmt: skip
        say("smoke test passed on the new revisions")

    def shift(self, to: dict[str, str], percent: int) -> None:
        for service, revision in to.items():
            split = f"{revision}={percent}"
            if percent < 100:
                split += f",{self.before[service]}={100 - percent}"
            self.gcloud(["run", "services", "update-traffic", service, f"--to-revisions={split}"])
        say(f"{percent}% of traffic on {', '.join(to.values())}")

    def watch(self, percent: int) -> None:
        since = self.now()
        self.smoke()
        self.sleep(WATCH_S)
        for service, revision in self.after.items():
            seen = self.counts(revision, since)
            total, errors = sum(seen.values()), seen.get("5xx", 0)
            say(f"{service} at {percent}%: {total} requests, {errors} server errors")
            if errors >= MIN_ERRORS and errors / total > MAX_ERROR_RATIO:
                raise RolloutFailed(f"{service}: {errors} of {total} requests failed")

    def roll_back(self) -> None:
        """Every service, even if one refuses: a service left behind is named at the end."""
        stuck = []
        for service, revision in self.before.items():
            try:
                self.shift({service: revision}, 100)
            except Exception as exc:
                say(f"{service}: could not go back to {revision}: {exc}")
                stuck.append(service)
        say(f"NOT rolled back: {', '.join(stuck)}" if stuck else "rolled back")


def gcloud(project: str, region: str) -> Gcloud:  # pragma: no cover - runs gcloud
    def call(args: list[str]) -> str:
        command = ["gcloud", *args, f"--project={project}", f"--region={region}", "--quiet"]
        done = subprocess.run(command, capture_output=True, text=True, check=False)
        if done.returncode:
            raise RolloutFailed(f"gcloud {' '.join(args[:4])}: {done.stderr[-1500:]}")
        return done.stdout

    return call


def by_class(body: dict[str, Any]) -> dict[str, int]:
    out: dict[str, int] = {}
    for series in body.get("timeSeries", []):
        name = series["metric"]["labels"]["response_code_class"]
        out[name] = out.get(name, 0) + sum(
            int(p["value"].get("int64Value", 0)) for p in series["points"]
        )
    return out


def monitoring(project: str) -> Counts:  # pragma: no cover - calls Cloud Monitoring
    def counts(revision: str, since: datetime) -> dict[str, int]:
        token = subprocess.run(
            ["gcloud", "auth", "print-access-token"], capture_output=True, text=True, check=True
        ).stdout.strip()
        reply = httpx.get(
            f"https://monitoring.googleapis.com/v3/projects/{project}/timeSeries",
            params={
                "filter": 'metric.type="run.googleapis.com/request_count" AND '
                f'resource.labels.revision_name="{revision}"',
                "interval.startTime": (since - timedelta(minutes=1)).isoformat(),
                "interval.endTime": datetime.now(UTC).isoformat(),
            },
            headers={"Authorization": f"Bearer {token}"},
            timeout=30,
        )
        reply.raise_for_status()
        return by_class(reply.json())

    return counts


def pairs(values: list[str]) -> dict[str, str]:
    return dict(v.split("=", 1) for v in values)


def main() -> int:  # pragma: no cover - the entry point
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--region", required=True)
    parser.add_argument("--image", required=True)
    parser.add_argument("--smoke-env", action="append", default=[], metavar="NAME=SERVICE")
    parser.add_argument("services", nargs="+")
    args = parser.parse_args()
    rollout = Rollout(
        gcloud(args.project, args.region),
        monitoring(args.project),
        args.services,
        args.image,
        pairs(args.smoke_env),
    )
    try:
        rollout.run()
    except (RolloutFailed, httpx.HTTPError) as exc:
        say(f"release failed: {exc}")
        return 1
    say("release finished")
    return 0


if __name__ == "__main__":
    sys.exit(main())
