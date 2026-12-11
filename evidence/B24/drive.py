"""Drives the B24+B25 demo through the API of the built image, with the fake model."""

import json
import os
import urllib.error
import urllib.request
from typing import Any

BASE = os.environ["BASE"]
SCOPE = "MAT.DEMO"
LOG = "MAT.DEMO.DOM.LOG"
VERSION = "mat-demo-v1"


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


def say(title: str, status: int, body: Any) -> None:
    text = body.get("detail", body) if isinstance(body, dict) and status >= 400 else body
    print(f"{title}: HTTP {status} {json.dumps(text)[:900]}")


def act(item_id: str, action: str, **body: Any) -> tuple[int, Any]:
    version = call("GET", f"/v1/review/items/{item_id}", "demo-faculty")[1]["version"]
    return call(
        "POST", f"/v1/review/items/{item_id}/{action}", "demo-faculty", {"version": version, **body}
    )


def build(layer: str) -> dict[str, Any]:
    status, run = call("POST", f"/v1/layers/{layer}/generate", "demo-ops", {"scope_id": SCOPE})
    if status != 200:
        say(f"generate {layer}", status, run)
        return {}
    print(f"generate {layer}: HTTP {status} " + json.dumps(
        [{k: c[k] for k in ("concept_id", "status", "attempts")}
         | {"flags": [f["code"] for f in c["flags"]]} for c in run["concepts"]]
    ))  # fmt: skip
    return {c["concept_id"]: c["item_id"] for c in run["concepts"] if c["item_id"]}


def approve_all(items: dict[str, Any]) -> None:
    for item_id in items.values():
        done = act(item_id, "approve")
        assert done[0] == 200, done  # noqa: S101 - the demo stops if it fails


print("== L1-L4 and L9 approved, the vocabulary locked, then L5 approved (B20-B23)")
for layer in ("L1", "L2", "L3", "L4", "L9"):
    approve_all(build(layer))
status, proposal = call("POST", "/v1/vocabulary/lock", "demo-ops", {"scope_id": SCOPE})
print(f"vocabulary v{proposal['version']} locked: HTTP {act(proposal['item_id'], 'approve')[0]}")
approve_all(build("L5"))

print("== L6+7: one distractor template per eligible misconception x template pair")
l6 = build("L6")
draft = call("GET", f"/v1/review/items/{l6[LOG]}", "demo-faculty")[1]["draft"]
print("  first template:", json.dumps(draft["distractors"][0]))
approve_all(l6)

print("== L8: probes, every key solved independently (code execution) before staging")
l8 = build("L8")
item = call("GET", f"/v1/review/items/{l8[LOG]}", "demo-faculty")[1]
print("  first probe:", json.dumps(item["draft"]["probes"][0]))
print("  flags:", [f["code"] for f in item["flags"]])
approve_all(l8)
say("key checks", *call("GET", f"/v1/content/key-checks?scope_id={SCOPE}", "demo-faculty"))

print("== L1 back-links")
l1b = build("L1B")
approve_all(l1b)
say("back-links", *call("GET", f"/v1/layers/L1B/{LOG}", "demo-faculty"))

print("== option matching: one item per keyed past MCQ")
say("match as faculty", *call("POST", "/v1/content/match", "demo-faculty", {"scope_id": SCOPE}))
status, matched = call("POST", "/v1/content/match", "demo-ops", {"scope_id": SCOPE})
say("match", status, matched)
for q in matched["questions"]:
    if q["item_id"]:
        diag = call("GET", f"/v1/review/items/{q['item_id']}", "demo-faculty")[1]["draft"]
        for o in diag["options"]:
            print("  option:", json.dumps(o))
        print(f"  approve {q['question_id']}: HTTP {act(q['item_id'], 'approve')[0]}")

print("== compile a draft release from approved records, then publish it by review")
status, compiled = call("POST", "/v1/content/compile", "demo-ops",
                        {"scope_id": SCOPE, "version_id": VERSION})  # fmt: skip
say("compile", status, {k: compiled[k] for k in ("version_id", "summary", "item_id")})
for sample in compiled["samples"]:
    print("  sample card:", json.dumps(sample)[:700])
print(f"approve release: HTTP {act(compiled['item_id'], 'approve')[0]}")
say("compile again", *call("POST", "/v1/content/compile", "demo-ops",
                           {"scope_id": SCOPE, "version_id": VERSION}))  # fmt: skip
