"""Drives the B21 demo through the API of the built image, with the fake model."""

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


def build(layer: str) -> dict[str, Any]:
    status, run = call("POST", f"/v1/layers/{layer}/generate", "demo-ops", {"scope_id": SCOPE})
    show(f"generate {layer}", status, run)
    return {c["concept_id"]: c["item_id"] for c in run["concepts"] if c["item_id"]}


def approve(layer: str, items: dict[str, Any]) -> None:
    for concept, item_id in items.items():
        status, body = act(item_id, "approve")
        print(f"approve {layer} {concept}: HTTP {status} {body.get('state', body)}")


LOG, ROOT = "MAT.DEMO.DOM.LOG", "MAT.DEMO.DOM.ROOT"

print("== L2 before L1 is approved: every concept is blocked, no call")
build("L2")
print("== L1 built and approved (B20)")
approve("L1", build("L1"))

print("== L2: counts from SQL; the concepts without a question are staged with no call")
l2 = build("L2")
draft = call("GET", f"/v1/review/items/{l2[LOG]}", "demo-faculty")[1]
print("the log concept's prompt facts:", draft["source_ref"]["text"].split("\n\n")[1])
print("the draft:", json.dumps(draft["draft"]))
counted = {**draft["draft"], "difficulty_reason": "Asked in 2 papers."}
status, body = act(l2[LOG], "edit", payload=counted)
print(f"an edit stating a count: HTTP {status} {body.get('detail', body)}")
approve("L2", l2)

print("== L3 on the fill tier, from the approved L1 and L2")
l3 = build("L3")
objective = call("GET", f"/v1/review/items/{l3[LOG]}", "demo-faculty")[1]["draft"]
first = objective["objectives"][0]
vague = {**objective, "objectives": [{**first, "mastery": "good understanding"}]}
status, body = act(l3[LOG], "edit", payload=vague)
print(f"an edit with a vague mastery: HTTP {status} {body.get('detail', body)}")
approve("L3", l3)

print("== L4: the locked edge into the log concept is annotated; the others have none")
l4 = build("L4")
prereqs = call("GET", f"/v1/review/items/{l4[LOG]}", "demo-faculty")[1]["draft"]
print("the draft:", json.dumps(prereqs))
foreign = {**prereqs, "edges": [{**prereqs["edges"][0], "from_concept_id": "MAT.DEMO.DOM.RANGE"}]}
status, body = act(l4[LOG], "edit", payload=foreign)
print(f"an edit drawing a new edge: HTTP {status} {body.get('detail', body)}")
approve("L4", l4)

print("== read back, then run again")
for layer in ("L2", "L3", "L4"):
    status, body = call("GET", f"/v1/layers/{layer}/{LOG}", "demo-faculty")
    record = json.dumps(body["record"])[:400]
    print(f"read {layer}: HTTP {status} state={body['state']} record={record}")
build("L2")
