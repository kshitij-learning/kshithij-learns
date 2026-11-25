"""Step queues (baseline §5, §7.2; B07): one queue per job class.

`LocalQueue` runs steps in this process: in the background for local runs, or on `drain()`
for tests. `CloudTasksQueue` posts each step to the worker endpoint through Cloud Tasks; the
task name is derived from the step, attempt and generation, so a duplicate enqueue is dropped
by the queue itself. It is verified live at B09, when the worker has a public URL.
"""

import asyncio
import datetime
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID

from opentelemetry import propagate

log = logging.getLogger(__name__)
Executor = Callable[[UUID], Awaitable[object]]


@dataclass(frozen=True)
class Delivery:
    step_id: UUID
    queue: str
    attempt: int
    generation: int
    delay_seconds: float = 0.0

    @property
    def task_id(self) -> str:
        return f"step-{self.step_id}-a{self.attempt}-g{self.generation}"


class Queue(Protocol):
    async def enqueue(self, delivery: Delivery) -> None: ...


class LocalQueue:
    def __init__(self, background: bool = True) -> None:
        self.background = background
        self.executor: Executor | None = None
        self.pending: list[Delivery] = []
        self.seen: set[str] = set()
        self._tasks: set[asyncio.Task[None]] = set()

    def bind(self, executor: Executor) -> None:
        self.executor = executor

    async def enqueue(self, delivery: Delivery) -> None:
        if delivery.task_id in self.seen:  # like Cloud Tasks: a task name is used once
            return
        self.seen.add(delivery.task_id)
        if not self.background:
            self.pending.append(delivery)
            return
        task = asyncio.create_task(self._run(delivery))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _run(self, delivery: Delivery) -> None:
        if delivery.delay_seconds:
            await asyncio.sleep(delivery.delay_seconds)
        if self.executor is None:  # pragma: no cover - bound at startup
            raise RuntimeError("LocalQueue is not bound to an executor")
        try:
            await self.executor(delivery.step_id)
        except Exception:  # the engine records step failures; this only keeps the loop alive
            log.exception("local step %s failed outside the engine", delivery.step_id)

    async def drain(self, max_deliveries: int = 10_000) -> int:
        """Execute queued deliveries (and those they cause) until none are left."""
        done = 0
        while self.pending:
            if done >= max_deliveries:
                raise RuntimeError("drain did not settle; is a step re-queuing itself?")
            delivery = self.pending.pop(0)
            if self.executor is None:  # pragma: no cover - bound at startup
                raise RuntimeError("LocalQueue is not bound to an executor")
            await self.executor(delivery.step_id)
            done += 1
        return done


class CloudTasksQueue:
    def __init__(
        self,
        project: str,
        location: str,
        worker_url: str,
        service_account: str,
        client: Any = None,
    ) -> None:
        self.project = project
        self.location = location
        self.worker_url = worker_url.rstrip("/")
        self.service_account = service_account
        self._client = client

    def client(self) -> Any:
        if self._client is None:
            from google.cloud import tasks_v2

            self._client = tasks_v2.CloudTasksAsyncClient()
        return self._client

    def task(self, delivery: Delivery) -> dict[str, Any]:
        parent = f"projects/{self.project}/locations/{self.location}/queues/{delivery.queue}"
        headers = {"Content-Type": "application/json"}
        propagate.inject(headers)  # W3C trace context through the queue (§10)
        task: dict[str, Any] = {
            "name": f"{parent}/tasks/{delivery.task_id}",
            "http_request": {
                "http_method": "POST",
                "url": f"{self.worker_url}/v1/steps/{delivery.step_id}/execute",
                "headers": headers,
                "oidc_token": {
                    "service_account_email": self.service_account,
                    "audience": self.worker_url,
                },
            },
        }
        if delivery.delay_seconds:
            when = datetime.datetime.now(datetime.UTC) + datetime.timedelta(
                seconds=delivery.delay_seconds
            )
            task["schedule_time"] = when
        return {"parent": parent, "task": task}

    async def enqueue(self, delivery: Delivery) -> None:
        from google.api_core import exceptions

        request = self.task(delivery)
        try:
            await self.client().create_task(parent=request["parent"], task=request["task"])
        except exceptions.AlreadyExists:
            log.info("task %s already exists; duplicate enqueue dropped", delivery.task_id)
