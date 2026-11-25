"""The edit diff (B08): a JSON Patch from the draft to the edit, minimal and replayable."""

import copy
from typing import Any

import pytest

from kshitij.review.patch import json_patch


def apply(doc: Any, ops: list[dict[str, Any]]) -> Any:
    """A small RFC 6902 applier for add, remove and replace, to check patches replay."""
    doc = copy.deepcopy(doc)
    for op in ops:
        if op["path"] == "":
            doc = op["value"]
            continue
        *parents, last = [
            p.replace("~1", "/").replace("~0", "~") for p in op["path"].split("/")[1:]
        ]
        target = doc
        for part in parents:
            target = target[int(part)] if isinstance(target, list) else target[part]
        key: Any = int(last) if isinstance(target, list) else last
        if op["op"] == "remove":
            del target[key]
        elif op["op"] == "add" and isinstance(target, list):
            target.insert(key, op["value"])
        else:
            target[key] = op["value"]
    return doc


CASES = [
    ({"a": 1}, {"a": 1}, []),
    ({"a": 1}, {"a": 2}, [{"op": "replace", "path": "/a", "value": 2}]),
    ({"a": 1, "b": 2}, {"a": 1}, [{"op": "remove", "path": "/b"}]),
    ({"a": 1}, {"a": 1, "c": [1]}, [{"op": "add", "path": "/c", "value": [1]}]),
    (
        {"text": {"stem": "x", "hints": ["h1", "h2", "h3"]}},
        {"text": {"stem": "y", "hints": ["h1"]}},
        [
            {"op": "remove", "path": "/text/hints/2"},
            {"op": "remove", "path": "/text/hints/1"},
            {"op": "replace", "path": "/text/stem", "value": "y"},
        ],
    ),
    (
        {"l": [1]},
        {"l": [1, 2, 3]},
        [
            {"op": "add", "path": "/l/1", "value": 2},
            {"op": "add", "path": "/l/2", "value": 3},
        ],
    ),
    (
        {"a/b": 1, "m~n": 1},
        {"a/b": 2, "m~n": 2},
        [
            {"op": "replace", "path": "/a~1b", "value": 2},
            {"op": "replace", "path": "/m~0n", "value": 2},
        ],
    ),
    ({"flag": 1}, {"flag": True}, [{"op": "replace", "path": "/flag", "value": True}]),
    ({"v": {"x": 1}}, {"v": [1]}, [{"op": "replace", "path": "/v", "value": [1]}]),
    ({"a": 1}, [1], [{"op": "replace", "path": "", "value": [1]}]),
]


@pytest.mark.parametrize(("old", "new", "expected"), CASES)
def test_the_patch_is_minimal_and_replays_to_the_edit(old: Any, new: Any, expected: Any) -> None:
    ops = json_patch(old, new)

    assert ops == expected
    assert apply(old, ops) == new
