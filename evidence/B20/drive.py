"""Drives the B20 demo through the API of the built image, with the fake model."""

import json
import os
import urllib.error
import urllib.request
from typing import Any

BASE = os.environ["BASE"]
SCOPE = "MAT.DEMO"


def token(uid: str) -> str:
    with open(".dev-auth/" + uid + ".token") as f:
        return f.read()


def call(method: str, path: str, uid: str, body: Any = None) -> tuple[int, Any]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)  # noqa: S310 - localhost
    req.add_header("Authorization", token(uid))
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:  # noqa: S310 - localhost
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def show(title: str, status: int, body: Any) -> None:
    if isinstance(body, dict) and "concepts" in body:
        body = {
            "subject": body["subject"],
            "cost_usd": body["cost_usd"],
            "concepts": [
                {k: c[k] for k in ("concept_id", "status", "reason", "attempts")}
                | {"flags": [f["code"] for f in c["flags"]]}
                for c in body["concepts"]
            ],
        }
    print(f"{title}: HTTP {status} {json.dumps(body)[:900]}")


def act(item_id: str, action: str, **body: Any) -> tuple[int, Any]:
    version = call("GET", f"/v1/review/items/{item_id}", "demo-faculty")[1]["version"]
    return call(
        "POST", f"/v1/review/items/{item_id}/{action}", "demo-faculty", {"version": version, **body}
    )


print("== gate: the manifest is not locked yet")
show("generate", *call("POST", "/v1/layers/L1/generate", "demo-ops", {"scope_id": SCOPE}))
print("== lock (the demo graph stands in for B10's, which waits for faculty)")
print(os.popen(os.environ["LOCK"]).read().strip() or "locked")  # noqa: S605 - the demo's SQL
print("== generate L1 for the chapter (B20)")
status, run = call("POST", "/v1/layers/L1/generate", "demo-ops", {"scope_id": SCOPE})
show("generate", status, run)
items = {c["concept_id"]: c["item_id"] for c in run["concepts"]}
first, second, third = list(items)
staged = call("GET", f"/v1/review/items/{items[first]}", "demo-faculty")[1]
print(f"item {first}: kind={staged['kind']} layer={staged['layer']} flags={staged['flags']}")
print("source beside the draft:")
print("  " + staged["source_ref"]["text"].replace("\n", "\n  ")[:700])
print("draft:", json.dumps(staged["draft"])[:500])
print("== faculty decide")
bad = {**staged["draft"], "traps": ["Same slip.", "same slip."]}
show("edit that breaks a rule", *act(items[first], "edit", payload=bad))
show("approve " + first, *act(items[first], "approve"))
show("approve " + second, *act(items[second], "approve"))
show(
    "reject " + third,
    *act(items[third], "reject", reason="Needs worked numbers.", reason_code="incomplete"),
)
show("read " + first, *call("GET", f"/v1/layers/L1/{first}", "demo-faculty"))
print("== run again: approved skipped, the rejected one rebuilt")
show("generate", *call("POST", "/v1/layers/L1/generate", "demo-ops", {"scope_id": SCOPE}))
print("== refused")
show(
    "faculty generate", *call("POST", "/v1/layers/L1/generate", "demo-faculty", {"scope_id": SCOPE})
)
show("unknown node", *call("POST", "/v1/layers/L1/generate", "demo-ops", {"scope_id": "MAT.NOPE"}))
