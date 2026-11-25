"""Pipelines as data and the two queue adapters (B07)."""

import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from google.api_core import exceptions
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from pydantic import ValidationError

from kshitij.orchestrator.dag import Stage, load_pipelines
from kshitij.orchestrator.queues import CloudTasksQueue, Delivery, LocalQueue

# --- the DAG -------------------------------------------------------------------------------


def test_the_layer_pipeline_is_the_two_pass_order() -> None:
    layers = load_pipelines()["layers"]

    assert layers.stages == (
        Stage(0, "node", ("L1.core", "L2", "L3", "L4", "L9.core")),
        Stage(1, "subject", ("vocab_lock",)),
        Stage(2, "node", ("L5", "L6L7", "L8", "backlinks", "compile", "publish")),
    )
    assert set(layers.steps["backlinks"].after) == {"L6L7", "L8"}  # L6L7 ‖ L8
    assert layers.steps["L6L7"].queue == "matching"
    assert layers.stage_of("L8").index == 2


def write(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "pipelines.toml"
    path.write_text(body)
    return path


def step(name: str, after: str = "", scope: str = "node", queue: str = "default") -> str:
    deps = ", ".join(f'"{a}"' for a in after.split()) if after else ""
    return f'[pipelines.p.steps.{name}]\nscope = "{scope}"\nafter = [{deps}]\nqueue = "{queue}"\n'


def test_barriers_split_stages_and_parallel_subject_steps_follow_each_other(tmp_path: Path) -> None:
    body = (
        step("a")
        + step("lock1", "a", "subject")
        + step("lock2", "a", "subject")
        + step("b", "lock1 lock2")
        + step("c", "b")
    )
    stages = load_pipelines(write(tmp_path, body))["p"].stages

    assert [(s.scope, s.steps) for s in stages] == [
        ("node", ("a",)),
        ("subject", ("lock1",)),
        ("subject", ("lock2",)),
        ("node", ("b", "c")),
    ]
    assert [s.index for s in stages] == [0, 1, 2, 3]


@pytest.mark.parametrize(
    ("body", "error"),
    [
        (step("a", "ghost"), "waits for unknown ghost"),
        (step("a", "b") + step("b", "a"), "has a cycle"),
        (step("a", queue="nowhere"), "queue"),
        (step("a", scope="topic"), "scope"),
        ("[pipelines.p]\nsteps = {}\n", "steps"),
    ],
)
def test_bad_pipelines_are_refused_at_startup(tmp_path: Path, body: str, error: str) -> None:
    with pytest.raises((ValueError, ValidationError), match=error):
        load_pipelines(write(tmp_path, body))


# --- the local queue -----------------------------------------------------------------------


async def test_the_local_queue_drains_and_drops_a_reused_task_name() -> None:
    seen: list[Any] = []
    queue = LocalQueue(background=False)

    async def execute(step_id: Any) -> None:
        seen.append(step_id)
        if len(seen) == 1:  # a step that queues another
            await queue.enqueue(Delivery(uuid4(), "default", 1, 0))

    queue.bind(execute)
    first = Delivery(uuid4(), "default", 1, 0)
    await queue.enqueue(first)
    await queue.enqueue(first)  # same task name: dropped
    await queue.enqueue(Delivery(first.step_id, "default", 1, 1))  # a new generation is not

    assert await queue.drain() == 3
    assert seen[0] == seen[1] == first.step_id


async def test_a_runaway_drain_is_stopped() -> None:
    queue = LocalQueue(background=False)

    async def requeue(step_id: Any) -> None:
        await queue.enqueue(Delivery(uuid4(), "default", 1, 0))

    queue.bind(requeue)
    await queue.enqueue(Delivery(uuid4(), "default", 1, 0))

    with pytest.raises(RuntimeError, match="did not settle"):
        await queue.drain(max_deliveries=5)


async def test_the_background_queue_runs_and_survives_a_failing_step() -> None:
    import asyncio

    ran: list[Any] = []
    queue = LocalQueue()

    async def execute(step_id: Any) -> None:
        ran.append(step_id)
        raise RuntimeError("boom")

    queue.bind(execute)
    await queue.enqueue(Delivery(uuid4(), "default", 1, 0, delay_seconds=0.01))
    for _ in range(50):
        if ran:
            break
        await asyncio.sleep(0.01)

    assert len(ran) == 1


# --- Cloud Tasks ---------------------------------------------------------------------------


class FakeTasks:
    def __init__(self, error: Exception | None = None) -> None:
        self.created: list[dict[str, Any]] = []
        self.error = error

    async def create_task(self, parent: str, task: dict[str, Any]) -> None:
        self.created.append({"parent": parent, "task": task})
        if self.error:
            raise self.error


def cloud(client: Any = None) -> CloudTasksQueue:
    return CloudTasksQueue(
        "proj", "asia-south1", "https://worker.example/", "tasks@proj.iam", client=client
    )


async def test_a_cloud_task_posts_to_the_worker_with_an_oidc_token_and_the_trace() -> None:
    fake = FakeTasks()
    step_id = uuid4()
    tracer = TracerProvider().get_tracer("test")

    with tracer.start_as_current_span("enqueue"):
        trace_id = format(trace.get_current_span().get_span_context().trace_id, "032x")
        await cloud(fake).enqueue(Delivery(step_id, "layers", 2, 1, delay_seconds=10))

    (created,) = fake.created
    parent = "projects/proj/locations/asia-south1/queues/layers"
    task = created["task"]
    assert created["parent"] == parent
    assert task["name"] == f"{parent}/tasks/step-{step_id}-a2-g1"
    http = task["http_request"]
    assert http["url"] == f"https://worker.example/v1/steps/{step_id}/execute"
    assert http["oidc_token"] == {
        "service_account_email": "tasks@proj.iam",
        "audience": "https://worker.example",
    }
    assert trace_id in http["headers"]["traceparent"]
    assert task["schedule_time"] > datetime.datetime.now(datetime.UTC)


async def test_a_duplicate_task_is_dropped_quietly() -> None:
    queue = cloud(FakeTasks(exceptions.AlreadyExists("dup")))  # type: ignore[no-untyped-call]

    await queue.enqueue(Delivery(uuid4(), "default", 1, 0))  # no error

    assert "schedule_time" not in queue.task(Delivery(uuid4(), "default", 1, 0))["task"]


def test_the_cloud_tasks_client_is_made_once(monkeypatch: pytest.MonkeyPatch) -> None:
    from google.cloud import tasks_v2

    made: list[int] = []

    def client() -> object:
        made.append(1)
        return object()

    monkeypatch.setattr(tasks_v2, "CloudTasksAsyncClient", client)
    queue = cloud()

    assert queue.client() is queue.client()
    assert made == [1]
