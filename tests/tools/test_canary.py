"""The gradual release (B50), against a stand-in for gcloud that keeps real traffic state."""

import json
from datetime import UTC, datetime
from typing import Any

import pytest

from tools.canary import Rollout, RolloutFailed, by_class

SERVICES = ["kshitij-api", "kshitij-chat"]


class Cloud:
    def __init__(self) -> None:
        self.traffic: dict[str, dict[str, int]] = {s: {f"{s}-1": 100} for s in SERVICES}
        self.tagged: dict[str, str] = {}
        self.smokes: list[str] = []
        self.splits: list[dict[str, int]] = []
        self.fail: set[str] = set()
        self.requests: dict[str, int] = {"2xx": 200}

    def __call__(self, args: list[str]) -> str:
        for word in self.fail:
            if word in " ".join(args):
                raise RolloutFailed(word)
        if args[:2] == ["run", "deploy"]:
            assert {"--no-traffic", "--image=img"} <= set(args)
            self.tagged[args[2]] = f"{args[2]}-2"
        elif args[1:3] == ["jobs", "execute"]:
            self.smokes.append(args[-1])
        elif args[2] == "update-traffic":
            split = dict(p.split("=") for p in args[4].removeprefix("--to-revisions=").split(","))
            self.traffic[args[3]] = {k: int(v) for k, v in split.items()}
            assert sum(self.traffic[args[3]].values()) == 100
            self.splits.append(self.traffic[args[3]])
        else:
            return json.dumps({"status": self.status(args[3])})
        return ""

    def status(self, service: str) -> dict[str, Any]:
        rows: list[dict[str, Any]] = [
            {"revisionName": r, "percent": p} for r, p in self.traffic[service].items()
        ]
        if tagged := self.tagged.get(service):
            url = f"https://candidate---{service}"
            rows.append({"revisionName": tagged, "tag": "candidate", "url": url})
        return {"url": f"https://{service}", "traffic": rows}


@pytest.fixture
def cloud() -> Cloud:
    return Cloud()


def rollout(cloud: Cloud) -> Rollout:
    return Rollout(
        cloud,
        lambda revision, since: cloud.requests,
        SERVICES,
        "img",
        {"API_TARGET": "kshitij-api", "CHAT_TARGET": "kshitij-chat"},
        sleep=lambda s: None,
        now=lambda: datetime(2026, 12, 25, tzinfo=UTC),
    )


OLD = {s: {f"{s}-1": 100} for s in SERVICES}


def test_a_good_release_takes_ten_percent_then_everything(cloud: Cloud) -> None:
    rollout(cloud).run()
    assert cloud.splits == [
        {"kshitij-api-2": 10, "kshitij-api-1": 90},
        {"kshitij-chat-2": 10, "kshitij-chat-1": 90},
        {"kshitij-api-2": 100},
        {"kshitij-chat-2": 100},
    ]
    env = (
        "--update-env-vars=API_TARGET=https://candidate---kshitij-api,"
        "CHAT_TARGET=https://candidate---kshitij-chat"
    )
    assert cloud.smokes == [env] * 3  # before any traffic, at 10% and at 100%


@pytest.mark.parametrize("broken", ["jobs execute", "deploy kshitij-chat", "kshitij-chat-2=10"])
def test_any_failure_puts_every_service_back(cloud: Cloud, broken: str) -> None:
    cloud.fail = {broken}
    with pytest.raises(RolloutFailed):
        rollout(cloud).run()
    assert cloud.traffic == OLD


def test_server_errors_put_every_service_back(cloud: Cloud) -> None:
    cloud.requests = {"2xx": 197, "5xx": 3}
    with pytest.raises(RolloutFailed, match="3 of 200"):
        rollout(cloud).run()
    assert cloud.traffic == OLD


@pytest.mark.parametrize("seen", [{"2xx": 5, "5xx": 2}, {"2xx": 997, "5xx": 3}, {}])
def test_a_few_errors_or_no_traffic_do_not_stop_it(cloud: Cloud, seen: dict[str, int]) -> None:
    cloud.requests = seen
    rollout(cloud).run()
    assert cloud.traffic["kshitij-api"] == {"kshitij-api-2": 100}


def test_a_service_that_cannot_go_back_is_named(
    cloud: Cloud, capsys: pytest.CaptureFixture[str]
) -> None:
    cloud.fail = {"jobs execute", "kshitij-api-1=100"}
    with pytest.raises(RolloutFailed, match="jobs execute"):
        rollout(cloud).run()
    assert cloud.traffic["kshitij-chat"] == OLD["kshitij-chat"]
    assert "NOT rolled back: kshitij-api" in capsys.readouterr().out


def test_an_unfinished_split_is_not_built_on(cloud: Cloud) -> None:
    cloud.traffic["kshitij-chat"] = {"a": 90, "b": 10}
    with pytest.raises(RolloutFailed, match="split"):
        rollout(cloud).run()
    assert not cloud.tagged


def test_monitoring_points_are_added_up_by_class() -> None:
    def series(name: str, *values: str) -> dict[str, Any]:
        points = [{"value": {"int64Value": v}} for v in values]
        return {"metric": {"labels": {"response_code_class": name}}, "points": points}

    body = {"timeSeries": [series("2xx", "3", "4"), series("2xx", "1"), series("5xx", "2")]}
    assert by_class(body) == {"2xx": 8, "5xx": 2}
    assert by_class({}) == {}
