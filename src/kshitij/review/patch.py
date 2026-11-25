"""The diff an edit records: a JSON Patch (RFC 6902) from the draft to the edited payload.

Objects are compared key by key and arrays index by index, so a one-word change in a long
record is one `replace`, not the whole record. Applying the patch to the draft gives the edit.
"""

from typing import Any


def json_patch(old: Any, new: Any, path: str = "") -> list[dict[str, Any]]:
    if isinstance(old, dict) and isinstance(new, dict):
        ops: list[dict[str, Any]] = [
            {"op": "remove", "path": f"{path}/{_escape(key)}"}
            for key in sorted(old.keys() - new.keys())
        ]
        for key in sorted(new.keys()):
            where = f"{path}/{_escape(key)}"
            if key in old:
                ops.extend(json_patch(old[key], new[key], where))
            else:
                ops.append({"op": "add", "path": where, "value": new[key]})
        return ops
    if isinstance(old, list) and isinstance(new, list):
        common = min(len(old), len(new))
        ops = []
        for index in range(common):
            ops.extend(json_patch(old[index], new[index], f"{path}/{index}"))
        ops.extend(
            {"op": "add", "path": f"{path}/{index}", "value": new[index]}
            for index in range(common, len(new))
        )
        # Highest index first, so each removal leaves the earlier indexes in place.
        ops.extend(
            {"op": "remove", "path": f"{path}/{index}"}
            for index in reversed(range(common, len(old)))
        )
        return ops
    if type(old) is type(new) and old == new:  # True == 1 in Python, but not in JSON
        return []
    return [{"op": "replace", "path": path, "value": new}]


def _escape(key: str) -> str:
    """JSON Pointer escaping (RFC 6901): '~' then '/'."""
    return key.replace("~", "~0").replace("/", "~1")
