"""A migrated database with the fixture loaded, two seeded students and an app pinned to the
fixture version (B30)."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from kshitij.content import fixture
from kshitij.db import demo_seed, migrate
from kshitij.main import create_app
from tests.kernel.conftest import make_settings
from tools import dev_token

VERSION = "fixture-functions-domain-v2"
CHAPTER = "FIX.MAT.FUNC"


@dataclass
class World:
    client: TestClient
    url: str
    keys: Path
    students: dict[str, Any]

    def auth(self, uid: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {dev_token.mint(self.keys, uid, 'test-project')}"}

    def rows(self, sql: str, *args: object) -> list[tuple[Any, ...]]:
        with psycopg.connect(self.url) as conn:
            return conn.execute(sql, args).fetchall()


def build(url: str, keys: Path, **settings: object) -> TestClient:
    return TestClient(create_app(make_settings(keys, database_url=url, **settings)))


@pytest.fixture
def world(database_url: str, tmp_path: Path) -> Iterator[World]:
    migrate.main(["upgrade", "head"])
    dev_token.init(tmp_path)
    students = {}
    with psycopg.connect(database_url, autocommit=True) as conn:
        fixture.load(conn, fixture.read_spec(), "owner")
        for uid in ("student-a", "student-b"):
            students[uid], _ = demo_seed.student(conn, uid, uid, "test")
        conn.execute(
            "INSERT INTO user_roles (auth_uid, role, granted_by) VALUES "
            "('faculty-1', 'faculty', 't'), ('no-profile', 'student', 't')"
        )
    client = build(database_url, tmp_path, content_version=VERSION)
    with client:
        yield World(client, database_url, tmp_path, students)


Answer = Callable[..., Any]


@pytest.fixture
def answer(world: World) -> Answer:
    """POST /v1/answers as a student, with a fresh Idempotency-Key unless one is given."""
    counter = iter(range(1_000_000))

    def post(uid: str = "student-a", key: str | None = None, **body: object) -> Any:
        headers = {**world.auth(uid), "Idempotency-Key": key or f"k{next(counter)}"}
        return world.client.post("/v1/answers", json=body, headers=headers)

    return post


def option_for(
    world: World, card_type: str | None, question_id: str | None = None
) -> tuple[str, str]:
    """(question_id, label) of an option whose card has `card_type`; None means the right one."""
    if card_type is None:
        sql = "SELECT question_id, option_label FROM question_options WHERE is_correct"
        args: tuple[object, ...] = ()
    else:
        sql = (
            "SELECT o.question_id, o.option_label FROM diagnostic_cards c "
            "JOIN question_options o USING (option_id) WHERE c.card_type = %s"
        )
        args = (card_type,)
    rows = world.rows(sql + " ORDER BY 1, 2", *args)
    return next(r for r in rows if question_id in (None, r[0]))


# Option letters come from the fixture itself, so no test assumes where a key sits (fixture
# v2 spreads the keys across A-D).
SPEC = fixture.read_spec()


def right(question_id: str) -> str:
    """The right option's letter (or the numeric value)."""
    return next(q.correct_answer for q in SPEC.questions if q.question_id == question_id)


def option(question_id: str, kind: str, misconception: str | None = None) -> str:
    """The letter of a wrong option whose diagnosis is `kind` (and names `misconception`)."""
    q = next(q for q in SPEC.questions if q.question_id == question_id)
    return next(
        o.label
        for o in q.options
        if o.diagnosis is not None
        and o.diagnosis.type == kind
        and misconception in (None, getattr(o.diagnosis, "misconception_id", None))
    )


def probe_key(answer: dict[str, Any]) -> str:
    return str(answer["card"]["probe"]["correct_label"])


def probe_miss(answer: dict[str, Any]) -> str:
    """A wrong letter for the probe on this answer's card."""
    probe = answer["card"]["probe"]
    return str(next(o["label"] for o in probe["options"] if o["label"] != probe["correct_label"]))
