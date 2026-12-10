"""Drives the B23 demo through the API of the built image, with the fake model."""

import json
import os
import urllib.error
import urllib.request
from typing import Any

BASE = os.environ["BASE"]
SCOPE = "MAT.DEMO"
LOG = "MAT.DEMO.DOM.LOG"
CSV = "file:///tmp/kshitij-papers/legacy/demo.csv"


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
        assert act(item_id, "approve")[0] == 200  # noqa: S101 - the demo stops if it fails


print("== L1-L4 and L9 approved (B20-B22); L5 waits for the vocabulary lock")
for layer in ("L1", "L2", "L3", "L4", "L9"):
    approve_all(build(layer))
build("L5")
status, proposal = call("POST", "/v1/vocabulary/lock", "demo-ops", {"scope_id": SCOPE})
print(f"vocabulary v{proposal['version']} locked: HTTP {act(proposal['item_id'], 'approve')[0]}")

print("== the bake-off: both models, each arm staged blind as A or B")
status, body = call("POST", "/v1/l5/bakeoff", "demo-faculty", {"scope_id": SCOPE})
say("bake-off as faculty", status, body)
status, run = call("POST", "/v1/l5/bakeoff", "demo-ops", {"scope_id": SCOPE})
say("bake-off", status, {k: run[k] for k in ("run_id", "rule", "cost_usd")})
for a in run["arms"]:
    print("  arm:", json.dumps(a))
run_id = run["run_id"]
blind = call("GET", f"/v1/review/items/{run['arms'][0]['item_id']}", "demo-faculty")[1]
print(f"a blind item: kind={blind['kind']} keys={sorted(blind['draft'])}")
print("  its first record:", json.dumps(blind["draft"]["misconceptions"][0]))
say("score before review", *call("POST", f"/v1/l5/bakeoff/{run_id}/score", "demo-ops"))

print("== blind review: every A approved; every B edited (its last record removed)")
for a in run["arms"]:
    if not a["item_id"]:
        continue
    if a["label"] == "A":
        status, _ = act(a["item_id"], "approve")
    else:
        draft = call("GET", f"/v1/review/items/{a['item_id']}", "demo-faculty")[1]["draft"]
        status, _ = act(a["item_id"], "edit", payload={
            **draft, "misconceptions": draft["misconceptions"][:-1]})  # fmt: skip
    print(f"  {a['concept_id']} {a['label']}: HTTP {status}")
status, read = call("GET", f"/v1/l5/bakeoff/{run_id}", "demo-ops")
print(f"progress: HTTP {status} judged {read['judged']} of {read['to_judge']}")

print("== the golden set: the old bank loaded by an admin, matched, confirmed")
legacy = {"uri": CSV, "subject": "Mathematics", "scope_id": SCOPE}
say("load as ops", *call("POST", "/v1/eval/legacy-bank/import", "demo-ops", legacy))
say("load as admin", *call("POST", "/v1/eval/legacy-bank/import", "demo-admin", legacy))
status, recall = call("POST", f"/v1/l5/bakeoff/{run_id}/recall", "demo-ops", {})
say("recall", status, recall["measured"])
print(f"recall confirmed: HTTP {act(recall['item_id'], 'approve')[0]}")

print("== scored by the rule fixed before the run, then the chosen arm promoted")
status, report = call("POST", f"/v1/l5/bakeoff/{run_id}/score", "demo-ops")
say("score", status, {k: report[k] for k in ("reason", "author", "chosen_tier", "why")})
status, promoted = call("POST", f"/v1/l5/bakeoff/{run_id}/promote", "demo-ops")
say("promote", status, promoted)
say("promote again", *call("POST", f"/v1/l5/bakeoff/{run_id}/promote", "demo-ops"))
staged = {s["concept_id"]: s["item_id"] for s in promoted["staged"]}
item = call("GET", f"/v1/review/items/{staged[LOG]}", "demo-faculty")[1]
print(f"the promoted item: kind={item['kind']} flags={json.dumps(item['flags'])}")

print("== faculty checks on L5: evidence from the shown questions, tokens from the lock")
draft = item["draft"]
bad = {**draft, "misconceptions": [{**draft["misconceptions"][0], "paper_evidence": ["Q_NOPE"],
                                    "trigger_features": ["made_up"]}]}  # fmt: skip
say("an edit citing an unknown question and an unlocked token", *act(staged[LOG], "edit",
                                                                     payload=bad))  # fmt: skip
approve_all(staged)
status, body = call("GET", f"/v1/layers/L5/{LOG}", "demo-faculty")
first = body["record"]["misconceptions"][0]
print(f"read L5: HTTP {status} state={body['state']} first={json.dumps(first)[:600]}")
