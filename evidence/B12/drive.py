"""Drives the B12 demo through the API (stdlib only; the Mac's python3 is 3.9)."""

import json
import os
import struct
import urllib.error
import urllib.request

BASE = os.environ["BASE"]
PAPER = "JEE_APR26_4S2"


def token(uid):
    with open(".dev-auth/" + uid + ".token") as f:
        return f.read()


def call(method, path, uid, body=None, raw=False):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)  # noqa: S310 - localhost
    req.add_header("Authorization", token(uid))
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=600) as r:  # noqa: S310 - localhost
            payload = r.read()
            return r.status, (payload if raw else json.loads(payload))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def summary(title, status, body):
    print(f"{title}: HTTP {status}, cost ${body.get('cost_usd')}")
    for s in body.get("subjects", []):
        chunks = [
            (c["label"], c["first_page"], c["last_page"], c["passed"], c["attempts"])
            for c in s["chunks"]
        ]
        print(
            f"  {s['subject']}: {s['status']} {s['reason']} questions={s['questions']} "
            f"flagged={s['flagged']} failed={s['failed']} chunks={chunks}"
        )


def refused(title, status, body):
    print(f"{title}: HTTP {status} {body.get('code')}: {str(body.get('detail', ''))[:200]}")


def item(item_id):
    return call("GET", "/v1/review/items/" + item_id, "demo-faculty")[1]


def act(item_id, action, uid="demo-faculty", **body):
    version = item(item_id)["version"]
    return call("POST", f"/v1/review/items/{item_id}/{action}", uid, {"version": version, **body})


uri = os.environ["PAPER_URI"]
status, paper = call("POST", "/v1/papers/import", "demo-ops", {"uri": uri})
print(
    f"import {uri.rsplit('/', 1)[-1]}: HTTP {status}, {paper['paper_id']}, {paper['pages']} pages"
)
status, again = call("POST", "/v1/papers/import", "demo-ops", {"uri": uri})
print(f"import the same file again: HTTP {status}, {again['paper_id']}")
refused("transcribe before validation", *call("POST", f"/v1/papers/{PAPER}/transcribe", "demo-ops"))
call("POST", f"/v1/papers/{PAPER}/parse", "demo-ops")
status, checked = call("POST", f"/v1/papers/{PAPER}/validate", "demo-ops")
counts = checked["paper"]["by_subject"]
print(f"validate: HTTP {status}, {checked['paper']['state']}, by subject {counts}")
refused("faculty transcribe", *call("POST", f"/v1/papers/{PAPER}/transcribe", "demo-faculty"))

status, run = call("POST", f"/v1/papers/{PAPER}/transcribe", "demo-ops", {"run_cap_usd": "1"})
summary("transcribe", status, run)
summary("transcribe again", *call("POST", f"/v1/papers/{PAPER}/transcribe", "demo-ops"))
ids = {s["subject"]: s["item_id"] for s in run["subjects"]}

status, png = call("GET", f"/v1/papers/{PAPER}/pages/17", "demo-faculty", raw=True)
width, height = struct.unpack(">II", png[16:24])
print(f"page 17 for the Studio: HTTP {status}, {len(png)} bytes, PNG {width}x{height}")

maths = item(ids["Mathematics"])
print("Mathematics item:", maths["source_ref"]["title"], "pages", maths["source_ref"]["pages"])
print("  flags:", [(f["field"], f["code"]) for f in maths["flags"]])
for q in (
    maths["draft"]["questions"][:1]
    + maths["draft"]["questions"][9:10]
    + maths["draft"]["questions"][20:21]
):
    print(
        f"  Q{q['number']} {q['question_type']} id {q['source_question_id']} page {q['page']}: "
        f"{q['question_text'][:60]!r} "
        f"options {[(o['label'], o['source_option_id']) for o in q['options']]} "
        f"diagrams {[(d['page'], d['box']) for d in q['diagrams']]}"
    )

refused("ops approves", *act(ids["Physics"], "approve", "demo-ops"))
status, out = act(ids["Physics"], "approve")
print(f"faculty approve Physics: HTTP {status}, {out['state']}")
draft = maths["draft"]
draft["questions"][0]["question_text"] = "Find $x"
refused("faculty edit with broken LaTeX", *act(ids["Mathematics"], "edit", payload=draft))
draft["questions"][0]["question_text"] = "Find $x$ such that $x^2 = 1$."
status, out = act(ids["Mathematics"], "edit", payload=draft)
print(f"faculty edit Mathematics Q1: HTTP {status}, {out['state']}")
status, out = act(
    ids["Chemistry"], "reject", reason="Re-read the organic section", reason_code="unclear_wording"
)
print(f"faculty reject Chemistry: HTTP {status}, {out['state']}")
summary(
    "transcribe Chemistry again",
    *call("POST", f"/v1/papers/{PAPER}/transcribe", "demo-ops", {"subjects": ["Chemistry"]}),
)
status, state = call("GET", f"/v1/papers/{PAPER}/transcription", "demo-faculty")
print("transcription states:", [(s["subject"], s["state"], s["flags"]) for s in state["subjects"]])
