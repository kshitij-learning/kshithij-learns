"""Drives the B22 demo through the API of the built image, with the fake model."""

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


def build(layer: str, **extra: Any) -> dict[str, Any]:
    body = {"scope_id": SCOPE, **extra}
    status, run = call("POST", f"/v1/layers/{layer}/generate", "demo-ops", body)
    show(f"generate {layer}", status, run)
    return {c["concept_id"]: c["item_id"] for c in run["concepts"] if c["item_id"]}


def approve(layer: str, items: dict[str, Any]) -> None:
    for concept, item_id in items.items():
        status, body = act(item_id, "approve")
        print(f"approve {layer} {concept}: HTTP {status} {body.get('state', body)}")


LOG = "MAT.DEMO.DOM.LOG"
MERGED = "log_argument"  # a vocabulary token, not a secret

print("== L1-L4 built and approved (B20, B21); L9 before L4 is approved is blocked")
for layer in ("L1", "L2", "L3"):
    approve(layer, build(layer))
build("L9")
approve("L4", build("L4"))

print("== the vocabulary cannot be proposed before every concept has approved templates")
status, body = call("POST", "/v1/vocabulary/lock", "demo-ops", {"scope_id": SCOPE})
print(f"propose: HTTP {status} {body.get('detail', body)}")

print("== L9 core: 3 templates per concept, built from the approved L2 shapes")
l9 = build("L9")
draft = call("GET", f"/v1/review/items/{l9[LOG]}", "demo-faculty")[1]["draft"]
print("the first template:", json.dumps(draft["templates"][0]))
first = draft["templates"][0]
prose = {
    **first,
    "prompt_structure": "Generate a JEE MCQ on the domain of a log of some quadratic.",
    "parameter_slots": ["BASE"],
}
status, body = act(
    l9[LOG], "edit", payload={**draft, "templates": [prose, *draft["templates"][1:]]}
)
print(f"an edit in prose, without [PARAM_X] slots: HTTP {status} {body.get('detail', body)}")
approve("L9", l9)

print("== the vocabulary: proposed from the templates, then locked by faculty approval")
status, proposal = call("POST", "/v1/vocabulary/lock", "demo-ops", {"scope_id": SCOPE})
print(f"propose: HTTP {status} {json.dumps(proposal)}")
status, body = call("POST", "/v1/vocabulary/lock", "demo-faculty", {"scope_id": SCOPE})
print(f"propose as faculty: HTTP {status} {body.get('detail', body)}")
item = call("GET", f"/v1/review/items/{proposal['item_id']}", "demo-faculty")[1]
print("the proposal:", json.dumps(item["draft"]))
merged = {
    **item["draft"],
    "additions": [a for a in item["draft"]["additions"] if a["token"] != MERGED],
    "aliases": [{"from_token": "log_argument", "to_token": "domain_condition"}],
}
unmapped = {**merged, "aliases": []}
status, body = act(proposal["item_id"], "edit", payload=unmapped)
print(f"an edit dropping a token without an alias: HTTP {status} {body.get('detail', body)}")
status, body = act(proposal["item_id"], "edit", payload=merged)
print(
    f"an edit merging log_argument into domain_condition (the lock): HTTP {status} "
    f"{body.get('state', body)}"
)
status, body = call("GET", "/v1/vocabulary/Mathematics", "demo-faculty")
print(f"read: HTTP {status} {json.dumps(body)[:900]}")
status, body = call("POST", "/v1/vocabulary/lock", "demo-ops", {"scope_id": SCOPE})
print(f"propose again: HTTP {status} {body.get('detail', body)}")

print("== after the lock, a template token outside it is refused on approval")
again = build("L9", regenerate=True)
draft = call("GET", f"/v1/review/items/{again[LOG]}", "demo-faculty")[1]["draft"]
templates = [
    {**draft["templates"][0], "required_components": ["domain_condition", "new_idea"]},
    *draft["templates"][1:],
]
status, body = act(again[LOG], "edit", payload={**draft, "templates": templates})
print(f"an edit with a new token: HTTP {status} {body.get('detail', body)}")
status, body = call("GET", f"/v1/layers/L9/{LOG}", "demo-faculty")
first = json.dumps(body["record"]["templates"][0])
print(f"read L9: HTTP {status} state={body['state']} first={first}")
