"""Time windows and cursors shared by the cost and decision APIs (B06 decision 5)."""

import base64
import datetime
import json
from dataclasses import dataclass
from typing import Any

DEFAULT_DAYS = 30
MAX_DAYS = 366


class BadQuery(ValueError):
    """A window, cursor, dimension or entity reference that cannot be served."""


@dataclass(frozen=True)
class Window:
    """[start, end) in UTC, from inclusive calendar dates."""

    start: datetime.datetime
    end: datetime.datetime

    @classmethod
    def of(
        cls,
        since: datetime.date | None,
        until: datetime.date | None,
        today: datetime.date | None = None,
    ) -> "Window":
        last = until or today or datetime.datetime.now(datetime.UTC).date()
        first = since or last - datetime.timedelta(days=DEFAULT_DAYS - 1)
        if first > last:
            raise BadQuery(f"from ({first}) is after to ({last})")
        if (last - first).days + 1 > MAX_DAYS:
            raise BadQuery(f"a window is at most {MAX_DAYS} days")
        midnight = datetime.time(tzinfo=datetime.UTC)
        return cls(
            datetime.datetime.combine(first, midnight),
            datetime.datetime.combine(last + datetime.timedelta(days=1), midnight),
        )


def encode_cursor(position: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(position, default=str).encode()).decode()


def decode_cursor(cursor: str | None) -> dict[str, Any] | None:
    if cursor is None:
        return None
    try:
        position = json.loads(base64.urlsafe_b64decode(cursor.encode()))
    except (ValueError, UnicodeDecodeError) as exc:
        raise BadQuery("invalid cursor") from exc
    if not isinstance(position, dict):
        raise BadQuery("invalid cursor")
    return position


def entity_ref(ref: str) -> tuple[str, str]:
    """'<entity_type>:<entity_id>' as a pair; the id may itself contain ':'."""
    kind, sep, entity_id = ref.partition(":")
    if not sep or not kind or not entity_id:
        raise BadQuery(f"entity must be '<type>:<id>', not {ref!r}")
    return kind, entity_id
