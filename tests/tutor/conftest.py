"""The chat service on the fixture (B32): tutor mounted, the fake provider scripted per test,
two seeded students. Replies come as Server-Sent Events, parsed here into (event, data)."""

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from kshitij.content import fixture
from kshitij.db import demo_seed, migrate
from kshitij.llm.fake import FakeProvider
from kshitij.llm.types import ConverseRequest, ConverseResponse, ToolCall
from kshitij.main import create_app
from tests.kernel.conftest import make_settings
from tests.practice.conftest import SPEC, option, right
from tools import dev_token

VERSION = SPEC.version.version_id

Step = Callable[[ConverseRequest], ConverseResponse] | ConverseResponse


def say(text: str) -> ConverseResponse:
    return ConverseResponse(text, "STOP", 400, 0, 40, 0)


def use(name: str, **args: Any) -> ConverseResponse:
    return ConverseResponse(
        "", "STOP", 400, 0, 10, 0, calls=(ToolCall(name, args, f"c-{name}", b"sig"),)
    )


def returned_ids(request: ConverseRequest) -> list[str]:
    """Every id the conversation's tool results hold so far."""
    return [i for t in request.turns if t.role == "tool" for i in (t.result or {}).get("ids", [])]


@dataclass
class Chat:
    client: TestClient
    url: str
    keys: Path
    provider: FakeProvider
    students: dict[str, Any]

    def auth(self, uid: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {dev_token.mint(self.keys, uid, 'test-project')}"}

    def script(self, *steps: Step) -> None:
        """Each model call takes the next step; the last repeats."""
        queue = list(steps)

        def dialogue(request: ConverseRequest) -> ConverseResponse:
            step = queue.pop(0) if len(queue) > 1 else queue[0]
            return step if isinstance(step, ConverseResponse) else step(request)

        self.provider.dialogue = dialogue

    def ask(self, text: str, uid: str = "student-a", conversation: str | None = None) -> Any:
        body: dict[str, Any] = {"text": text}
        if conversation:
            body["conversation_id"] = conversation
        return self.client.post("/v1/tutor/messages", json=body, headers=self.auth(uid))

    def events(self, text: str, **kw: Any) -> list[tuple[str, dict[str, Any]]]:
        reply = self.ask(text, **kw)
        assert reply.status_code == 200, reply.text
        assert reply.headers["content-type"].startswith("text/event-stream")
        return parse(reply.text)

    def answer_of(self, events: list[tuple[str, dict[str, Any]]]) -> str:
        return "".join(d["text"] for e, d in events if e == "answer")

    def done(self, events: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
        return next(d for e, d in events if e == "done")

    def rows(self, sql: str, *args: object) -> list[tuple[Any, ...]]:
        with psycopg.connect(self.url) as conn:
            return conn.execute(sql, args).fetchall()

    def answer(self, uid: str, question: str, label: str) -> int:
        reply = self.client.post(
            "/v1/answers",
            json={"question_id": question, "option_label": label},
            headers={**self.auth(uid), "Idempotency-Key": f"{uid}-{question}-{label}"},
        )
        assert reply.status_code == 201, reply.text
        return int(reply.json()["answer_id"])


def parse(text: str) -> list[tuple[str, dict[str, Any]]]:
    out = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        out.append((lines["event"], json.loads(lines["data"])))
    return out


def build(url: str, keys: Path, **settings: object) -> TestClient:
    values: dict[str, object] = {
        "database_url": url,
        "content_version": VERSION,
        "tutor_enabled": True,
        "service_name": "kshitij-chat",
    }
    values.update(settings)
    return TestClient(create_app(make_settings(keys, **values)))


@pytest.fixture
def chat(database_url: str, tmp_path: Path) -> Iterator[Chat]:
    migrate.main(["upgrade", "head"])
    dev_token.init(tmp_path)
    students = {}
    with psycopg.connect(database_url, autocommit=True) as conn:
        fixture.load(conn, fixture.read_spec(), "owner")
        for uid in ("student-a", "student-b"):
            students[uid], _ = demo_seed.student(conn, uid, uid, "test")
        conn.execute(
            "INSERT INTO user_roles (auth_uid, role, granted_by) "
            "VALUES ('faculty-1', 'faculty', 't')"
        )
    client = build(database_url, tmp_path)
    with client:
        provider = client.app.state.tutor_gateway.provider  # type: ignore[attr-defined]
        yield Chat(client, database_url, tmp_path, provider, students)


__all__ = ["SPEC", "option", "right"]
