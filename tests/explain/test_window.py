"""Windows, cursors and entity references (B06 decision 5)."""

import datetime

import pytest

from kshitij.explain.window import BadQuery, Window, decode_cursor, encode_cursor, entity_ref

D = datetime.date
UTC = datetime.UTC


def test_the_default_window_is_the_last_30_days_in_utc() -> None:
    window = Window.of(None, None, today=D(2026, 11, 25))

    assert window.start == datetime.datetime(2026, 10, 27, tzinfo=UTC)
    assert window.end == datetime.datetime(2026, 11, 26, tzinfo=UTC)


def test_a_window_includes_both_dates() -> None:
    window = Window.of(D(2026, 11, 25), D(2026, 11, 25))

    assert window.end - window.start == datetime.timedelta(days=1)


@pytest.mark.parametrize(
    ("since", "until", "error"),
    [
        (D(2026, 11, 26), D(2026, 11, 25), "after"),
        (D(2025, 1, 1), D(2026, 1, 2), "366"),
    ],
)
def test_backwards_or_overlong_windows_are_refused(
    since: datetime.date, until: datetime.date, error: str
) -> None:
    with pytest.raises(BadQuery, match=error):
        Window.of(since, until)


def test_the_longest_window_is_366_days() -> None:
    window = Window.of(D(2025, 11, 25), D(2026, 11, 25))

    assert (window.end - window.start).days == 366


def test_cursors_round_trip_and_reject_garbage() -> None:
    assert decode_cursor(encode_cursor({"offset": 100})) == {"offset": 100}
    assert decode_cursor(None) is None
    for bad in ("not base64!", encode_cursor([1, 2])):  # type: ignore[arg-type]
        with pytest.raises(BadQuery, match="cursor"):
            decode_cursor(bad)


@pytest.mark.parametrize(
    ("ref", "pair"),
    [("concept:MAT.FUNC", ("concept", "MAT.FUNC")), ("url:https://x", ("url", "https://x"))],
)
def test_entity_references(ref: str, pair: tuple[str, str]) -> None:
    assert entity_ref(ref) == pair


@pytest.mark.parametrize("ref", ["concept", ":x", "concept:"])
def test_malformed_entity_references_are_refused(ref: str) -> None:
    with pytest.raises(BadQuery, match="<type>:<id>"):
        entity_ref(ref)
