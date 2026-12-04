"""Drives the B10 demo through the API (stdlib only; the Mac's python3 is 3.9)."""

import json
import os
import urllib.error
import urllib.request

BASE = os.environ["BASE"]
PENDING = "/v1/review/items?state=pending&limit=200&kind="


def token(uid):
    with open(".dev-auth/" + uid + ".token") as f:
        return f.read()


def call(method, path, uid, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)  # noqa: S310 - localhost
    req.add_header("Authorization", token(uid))
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=600) as r:  # noqa: S310 - localhost
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def summary(title, status, run):
    counts, flags = {}, {}
    for s in run["steps"]:
        key = s["status"] + (" (" + s["reason"] + ")" if s["reason"] else "")
        counts[key] = counts.get(key, 0) + 1
        for f in s["flags"]:
            flags[f["code"]] = flags.get(f["code"], 0) + 1
    print(f"{title}: HTTP {status}, {counts}; flags {flags}; cost ${run['cost_usd']}")


def refused(title, status, body):
    print(f"{title}: HTTP {status} {body['code']}: {body.get('detail', '')[:300]}")


def pending(kind):
    return call("GET", PENDING + kind, "demo-faculty")[1]["items"]


def approve_all(kind):
    items = pending(kind)
    for i in range(0, len(items), 50):
        batch = [{"item_id": x["item_id"], "version": x["version"]} for x in items[i : i + 50]]
        status, out = call(
            "POST", "/v1/review/items/bulk", "demo-faculty", {"action": "approve", "items": batch}
        )
        ok = sum(1 for r in out["results"] if r["ok"])
        print(f"faculty approve {len(batch)} {kind} items: HTTP {status}, {ok} ok")


def report(subject):
    r = call("GET", "/v1/graph/" + subject, "demo-faculty")[1]
    states = {}
    for c in r["chapters"]:
        key = c["state"] + "/edges " + c["edges"]
        states[key] = states.get(key, 0) + 1
    print(
        f"{subject} report: locked={r['locked']} chapters={states} concepts={r['concepts']} "
        f"approved={r['approved_concepts']} edges={r['edges']} "
        f"missing_phrasing={r['missing_phrasing']} cbse_only={r['cbse_only']} "
        f"stale={r['stale_citations']} sources_match_cut={r['sources_match_cut']} "
        f"cost=${r['cost_usd']}"
    )
    print(
        "  uncovered JEE units:", [u["unit"] + " " + u["title"][:30] for u in r["uncovered_units"]]
    )


report("Mathematics")
summary("Mathematics Pass 1", *call("POST", "/v1/graph/Mathematics/hierarchy", "demo-ops"))
summary("Mathematics Pass 1 again", *call("POST", "/v1/graph/Mathematics/hierarchy", "demo-ops"))
refused("Pass 3 before review", *call("POST", "/v1/graph/Mathematics/edges", "demo-ops"))
refused("faculty run Pass 1", *call("POST", "/v1/graph/Mathematics/hierarchy", "demo-faculty"))

# One staged chapter as faculty see it in the Studio: the draft, its flags, the source.
trig = next(x for x in pending("graph_chapter") if x["entity_id"] == "MAT.TRIG")
print(
    "MAT.TRIG item: flags",
    [f["code"] for f in trig["flags"]],
    "source:",
    trig["source_ref"]["title"],
)
for n in trig["draft"]["nodes"]:
    print(f"  L{n['level']} {n['concept_id']}  {n['name'][:40]}  {n['sources']}")

approve_all("graph_chapter")
summary("Mathematics Pass 2", *call("POST", "/v1/graph/Mathematics/properties", "demo-ops"))
summary("Mathematics Pass 3", *call("POST", "/v1/graph/Mathematics/edges", "demo-ops"))
refused("lock before edges are approved", *call("POST", "/v1/graph/Mathematics/lock", "demo-admin"))
refused("ops lock", *call("POST", "/v1/graph/Mathematics/lock", "demo-ops"))
approve_all("graph_edges")
status, locked = call("POST", "/v1/graph/Mathematics/lock", "demo-admin")
print(f"lock: HTTP {status}, locked={locked.get('locked')}")
refused("Pass 1 on a locked subject", *call("POST", "/v1/graph/Mathematics/hierarchy", "demo-ops"))
report("Mathematics")

summary("Physics Pass 1", *call("POST", "/v1/graph/Physics/hierarchy", "demo-ops"))
exp = next(x for x in pending("graph_chapter") if x["entity_id"] == "PHY.EXPERIMENTAL")
print(
    "PHY.EXPERIMENTAL (JEE only):", [(n["concept_id"], n["sources"]) for n in exp["draft"]["nodes"]]
)
report("Physics")
