"""Drives the M4 demo (B13-B16) through the API of the built image, with the fake model.

Run with `uv run python` so the corpus runner (kshitij.ops.corpus) is the one the job uses.
"""

import json
import os
import urllib.error
import urllib.request
from typing import Any

from kshitij.ops.corpus import corpus
from kshitij.ops.smoke import Reply

BASE = os.environ["BASE"]
PAPERS = {"JEE_APR26_4S2": os.environ["PAPER_URI"], "JEE_APR26_5S1": os.environ["PAPER_URI_2"]}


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
        with urllib.request.urlopen(req, timeout=600) as r:  # noqa: S310 - localhost
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def as_job(method: str, path: str, body: Any, headers: dict[str, str]) -> Reply:
    status, payload = call(method, path, "demo-ops", body)
    return Reply(status, payload, {})


def show(title: str, status: int, body: Any, keys: tuple[str, ...] = ()) -> None:
    picked = {k: body.get(k) for k in keys} if keys and isinstance(body, dict) else body
    if isinstance(body, dict) and "code" in body and status >= 400:
        picked = {"code": body["code"], "detail": str(body.get("detail", ""))[:160]}
    print(f"{title}: HTTP {status} {json.dumps(picked)[:900]}")


def item(item_id: str) -> Any:
    return call("GET", "/v1/review/items/" + item_id, "demo-faculty")[1]


def act(item_id: str, action: str, **body: Any) -> tuple[int, Any]:
    version = item(item_id)["version"]
    return call(
        "POST", f"/v1/review/items/{item_id}/{action}", "demo-faculty", {"version": version, **body}
    )


# --- B16 first pass: both papers imported, transcribed and staged; nothing approved yet ---
print("== corpus, first run (B16): every paper as far as it can go")
first = corpus(as_job, {}, [*PAPERS.values(), PAPERS["JEE_APR26_4S2"].replace("4s2", "missing")])

# --- faculty approve two subjects of 4 April Shift 2 (B12) ---
print("== faculty approve Mathematics and Physics of 4 April Shift 2")
for subject in ("Mathematics", "Physics"):
    states = call("GET", "/v1/papers/JEE_APR26_4S2/transcription", "demo-faculty")[1]
    item_id = next(s["item_id"] for s in states["subjects"] if s["subject"] == subject)
    status, _ = act(item_id, "approve")
    print(f"approve {subject}: HTTP {status}")

# --- B13: a hand-written key in NTA's shape (D7: no real key yet) ---
print("== answer key (B13)")
layout = call("GET", "/v1/papers/JEE_APR26_4S2", "demo-ops")[1]["layout"]
key = [
    {
        "nta_question_id": q["source_question_id"],
        "answer": q["option_ids"][(q["number"] % 4)]
        if q["question_type"] == "MCQ"
        else str(q["number"]),
    }
    for q in layout
    if q["number"] != 3
]
key[5]["answer"] = "B"  # a label is not an option id: refused, not guessed
key.append({"nta_question_id": "999999999", "answer": "1"})  # not on this paper
status, report = call(
    "POST",
    "/v1/papers/JEE_APR26_4S2/answer-key",
    "demo-ops",
    {"source": "hand-written test key in NTA form", "entries": key},
)
show("key v1", status, report, ("version", "missing", "foreign", "invalid", "dropped", "joined"))
print(f"  matched {len(report['matched'])}; awaiting approval {len(report['awaiting'])}")
show(
    "same key again",
    *call(
        "POST",
        "/v1/papers/JEE_APR26_4S2/answer-key",
        "demo-ops",
        {"source": "again", "entries": key},
    ),
)
key[6]["answer"] = "DROP"
status, report = call(
    "POST",
    "/v1/papers/JEE_APR26_4S2/answer-key",
    "demo-ops",
    {"source": "revised after challenges", "entries": key},
)
show("key v2", status, report, ("version", "dropped", "changed", "joined"))
show(
    "faculty upload",
    *call(
        "POST",
        "/v1/papers/JEE_APR26_4S2/answer-key",
        "demo-faculty",
        {"source": "x", "entries": key},
    ),
)

# --- B14: dedupe and calibration ---
print("== dedupe (B14)")
show(
    "run",
    *call("POST", "/v1/dedupe/run", "demo-ops", {}),
    ("questions", "hashed", "embedded", "threshold", "exact", "near", "cost_usd"),
)
show("again", *call("POST", "/v1/dedupe/run", "demo-ops", {}), ("embedded", "exact", "near"))
status, found = call("POST", "/v1/dedupe/calibrate", "demo-ops", {"paper_ids": list(PAPERS)})
print(
    f"calibrate: HTTP {status} same={len(found['same'])} different={len(found['different'])} "
    f"suggested={found['suggested']} (the fake model reads each question once, so no 'same' "
    "pairs here; live runs have re-read chunks)"
)

# --- B15: map Mathematics onto the locked demo graph ---
print("== concept mapping (B15)")
call("POST", "/v1/embeddings/backfill", "demo-ops", {"kind": "concepts"})
status, mapped = call("POST", "/v1/mapping/run", "demo-ops", {"subject": "Mathematics"})
show(
    "map",
    status,
    mapped,
    ("skipped", "review_item_ids", "frequency_rows", "co_tested_edges", "cost_usd"),
)
for m in mapped.get("mapped", [])[:3]:
    print(
        f"  {m['question_id']}: {m['signal']} {m['concept_id']} ({m['confidence']}) "
        f"of {m['candidates']}"
    )
show(
    "again",
    *call("POST", "/v1/mapping/run", "demo-ops", {"subject": "Mathematics"}),
    ("skipped", "mapped"),
)
show("Physics (not locked)", *call("POST", "/v1/mapping/run", "demo-ops", {"subject": "Physics"}))
first_q = mapped["mapped"][0]
status, agreement = call(
    "POST",
    "/v1/mapping/agreement",
    "demo-faculty",
    {
        "tags": [
            {"question_id": first_q["question_id"], "concept_id": first_q["concept_id"]},
            {"question_id": mapped["mapped"][1]["question_id"], "concept_id": "MAT.DEMO.CONIC"},
        ]
    },
)
show("agreement", status, agreement, ("tagged", "agreed", "agreement", "by_signal"))
show("history", *call("GET", f"/v1/mapping/questions/{first_q['question_id']}", "demo-faculty"))

# --- B16 again: resumes; nothing transcribed twice ---
print("== corpus, second run (B16)")
second = corpus(as_job, {}, list(PAPERS.values()))
