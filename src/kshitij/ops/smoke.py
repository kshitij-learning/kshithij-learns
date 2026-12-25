"""Post-deploy smoke test and the B09 exit demo, run as the `kshitij-smoke` Cloud Run job.

The job runs as the smoke service account and signs in with that account's own Google-signed
ID token from the metadata server, so nobody outside the project has to act as it (the
organization's domain policy forbids that; baseline v0.14).

    python -m kshitij.ops.smoke smoke   readiness and the account's roles; where content is
                                        pinned, the practice loop too (B30)
    python -m kshitij.ops.smoke demo    lock the dummy manifest, start the dummy run through
                                        Cloud Tasks, and wait until it succeeds
    python -m kshitij.ops.smoke demo-reset  put the Demo 1 accounts back to their start state
                                        (B45; dev and staging), and check Asha's story
    python -m kshitij.ops.smoke graph SUBJECT PASS [CAP]
                                        run one concept-graph pass (hierarchy, properties or
                                        edges) for a subject, four chapters per request, each
                                        request capped at CAP dollars (default 1); then print
                                        the subject's report (B10)
    python -m kshitij.ops.smoke graph-lock SUBJECT
                                        ask the P1 gate to lock a subject's graph (admin); a
                                        refusal prints every unmet condition (B10)
    python -m kshitij.ops.smoke paper URI
                                        import a paper already copied into the papers bucket
                                        (gs://...), then parse and validate it (B12)
    python -m kshitij.ops.smoke transcribe PAPER_ID [CAP]
                                        transcribe a valid paper's subjects, one request per
                                        subject, each capped at CAP dollars (default 1), and
                                        print each subject's state (B12)
    python -m kshitij.ops.smoke corpus URI...
                                        load every paper through B11-B15 and report (B16)
    python -m kshitij.ops.smoke dedupe [PAPER_ID]
                                        hash, embed and flag duplicates (B14)
    python -m kshitij.ops.smoke calibrate PAPER_ID...
                                        the dedupe threshold, from transcriptions (B14)
    python -m kshitij.ops.smoke map SUBJECT [PAPER_ID] [CAP]
                                        map approved questions onto the locked graph (B15)
    python -m kshitij.ops.smoke layer LAYER SCOPE_ID [CAP]
                                        build a layer (L1-L4) for the locked concepts at or
                                        under a node, capped at CAP dollars (default 1); a
                                        line per concept (B20, B21). Safe to run again: staged
                                        and approved concepts are skipped, and a concept whose
                                        previous layer is not approved is blocked
    python -m kshitij.ops.smoke read LAYER CONCEPT_ID
                                        read only: a concept's approved layer record, one JSON
                                        line (v0.50)
    python -m kshitij.ops.smoke revise LAYER CONCEPT_ID
                                        stage the approved record again, unchanged and with no
                                        model call, for faculty to correct (L5 only, v0.50)
    python -m kshitij.ops.smoke explain ENTITY
                                        read only: the decision chain behind a record and what
                                        every call in it cost, e.g. questions:<id> (Demo 2)

API_URL names the API; CHAT_URL, where set, the chat service, which then gets one tutor
question (B32); SMOKE_CONCEPT the topic the practice check uses (default Conic
Sections, MAT.CONICS, since the B25 switch-over). A release (tools/canary.py) sets API_TARGET,
CHAT_TARGET and WEB_TARGET to send `smoke` to the new revisions' own addresses. Each line
printed is JSON, so the job's log reads as a transcript.
"""

import argparse
import json
import os
import sys
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

Call = Callable[[str, str, dict[str, Any] | None, dict[str, str]], "Reply"]


@dataclass(frozen=True)
class Reply:
    status: int
    body: Any
    headers: dict[str, str]


class SmokeFailed(RuntimeError):
    pass


def say(step: str, **fields: Any) -> None:
    print(json.dumps({"step": step, **fields}, default=str), flush=True)


def expect(reply: Reply, status: int, step: str) -> Any:
    say(step, status=reply.status, body=reply.body, traceparent=reply.headers.get("traceparent"))
    if reply.status != status:
        raise SmokeFailed(f"{step}: expected {status}, got {reply.status}")
    return reply.body


def smoke(call: Call, auth: dict[str, str], concept: str = "MAT.CONICS") -> None:
    # /healthz is reserved by Cloud Run's front end on run.app URLs (it answers 404 there), so
    # only the startup probe, inside the instance, uses it. Readiness implies liveness.
    ready = expect(call("GET", "/readyz", None, {}), 200, "readyz")
    me = expect(call("GET", "/v1/me", None, auth), 200, "me")
    if not {"ops", "admin"} <= set(me["roles"]):
        raise SmokeFailed(f"the smoke account lacks ops and admin: {me['roles']}")
    if ready.get("content_versions"):
        practice(call, auth, concept)


def web(call: Call) -> None:
    """B50: the web app answers, serves sign-in, and reaches the API through its proxy."""
    for path, status in (("/api/health", 200), ("/sign-in", 200), ("/api/v1/me", 401)):
        found = call("GET", path, None, {}).status
        say("web", path=path, status=found)
        if found != status:
            raise SmokeFailed(f"web {path}: expected {status}, got {found}")


def practice(call: Call, auth: dict[str, str], concept: str) -> None:
    """The B30 loop on served content: a question comes back without its key; every wrong
    answer gets a card and the right one none; the report reads the card back. Then, where
    a card carries a probe, the B31 loop."""
    served = expect(
        call("GET", f"/v1/practice/next?concept_id={concept}", None, auth), 200, "practice next"
    )
    question = served["question"]
    labels = [o["label"] for o in question["options"]]
    tries = [{"option_label": label} for label in labels] or [{"numeric_answer": "-999999"}]
    right, wrong = 0, []
    for answer in tries:
        keyed = {**auth, "Idempotency-Key": f"smoke-{uuid.uuid4().hex}"}
        body = {"question_id": question["question_id"], **answer}
        out = expect(call("POST", "/v1/answers", body, keyed), 201, "answer")
        if out["is_correct"] == (out["card"] is not None):
            raise SmokeFailed(
                f"answer {out['answer_id']}: a card must come with a wrong answer only"
            )
        right += out["is_correct"]
        if not out["is_correct"]:
            wrong.append(out)
    if not wrong or (labels and right != 1):
        raise SmokeFailed(f"{question['question_id']}: {right} right, {len(wrong)} wrong")
    report = expect(call("GET", f"/v1/reports/{wrong[0]['answer_id']}", None, auth), 200, "report")
    if report["card"] != wrong[0]["card"]:
        raise SmokeFailed("the report does not show the card the answer returned")
    probed = next((w for w in wrong if w["card"].get("probe")), None)
    if probed is not None:
        probe_gap(call, auth, probed)


def probe_gap(call: Call, auth: dict[str, str], wrong: dict[str, Any]) -> None:
    """The B31 loop: answering the card's probe moves the gap profile, and /v1/me/gaps shows
    the probe as the latest evidence."""
    probe = wrong["card"]["probe"]
    keyed = {**auth, "Idempotency-Key": f"smoke-{uuid.uuid4().hex}"}
    body = {"answer_id": wrong["answer_id"], "option_label": probe["correct_label"]}
    out = expect(call("POST", f"/v1/probes/{probe['probe_id']}/answer", body, keyed), 201, "probe")
    if not out["is_correct"] or not out["gaps"]:
        raise SmokeFailed(f"probe {probe['probe_id']}: marked wrong, or no gap moved")
    concept = out["gaps"][0]["concept_id"]
    found = expect(call("GET", f"/v1/me/gaps?concept_id={concept}", None, auth), 200, "gaps")
    latest = found["gaps"][0]["evidence"][0] if found["gaps"] else {}
    if latest.get("probe_answer_id") != out["probe_answer_id"]:
        raise SmokeFailed(f"{concept}: the probe answer is not the latest evidence")


def demo(call: Call, auth: dict[str, str], timeout: float = 300, poll: float = 2) -> dict[str, Any]:
    smoke(call, auth)
    expect(call("POST", "/v1/manifest/lock", {"subject": "Mathematics"}, auth), 200, "lock")
    keyed = {**auth, "Idempotency-Key": f"b09-demo-{uuid.uuid4().hex[:8]}"}
    run = expect(
        call("POST", "/v1/runs", {"pipeline": "dummy", "subject": "Mathematics"}, keyed),
        201,
        "start run",
    )
    deadline = time.monotonic() + timeout
    while run["state"] not in ("succeeded", "failed", "blocked", "budget_hold"):
        if time.monotonic() > deadline:
            raise SmokeFailed(f"run {run['run_id']} still {run['state']} after {timeout}s")
        time.sleep(poll)
        run = call("GET", f"/v1/runs/{run['run_id']}", None, auth).body
    say("run finished", run=run)
    if run["state"] != "succeeded":
        raise SmokeFailed(f"run {run['run_id']} ended {run['state']}")
    return dict(run)


TUTOR_OUTCOMES = {"answered", "declined"}  # a cap or a failed guard means something is wrong


def tutor(call: Call, auth: dict[str, str]) -> dict[str, Any]:
    """B32: one question to the tutor; the stream must finish with an answer or the fixed
    decline, never a fallback, a budget stop, a block or an error."""
    reply = call("POST", "/v1/tutor/messages", {"text": "What should I revise first?"}, auth)
    if reply.status != 200 or not isinstance(reply.body, str):
        raise SmokeFailed(f"tutor: expected a stream, got {reply.status}")
    events = [
        (lines["event"], json.loads(lines["data"]))
        for block in reply.body.strip().split("\n\n")
        if (lines := dict(line.split(": ", 1) for line in block.splitlines()))
    ]
    say("tutor", events=[e for e, _ in events])
    done = next((d for e, d in events if e == "done"), None)
    if done is None or done["outcome"] not in TUTOR_OUTCOMES:
        raise SmokeFailed(f"tutor: ended {done or events[-1]}")
    return dict(done)


def demo_reset(call: Call, auth: dict[str, str]) -> dict[str, Any]:
    """B45: reset the demo, then check the start state Demo 1 relies on."""
    out = expect(call("POST", "/v1/demo/reset", None, auth), 200, "demo reset")
    accounts = {a["auth_uid"]: a for a in out["accounts"]}
    asha = accounts.get("demo-student-asha", {}).get("seeded", {})
    if asha.get("answers", 0) < 1 or "demo-admin" not in accounts:
        raise SmokeFailed(f"demo reset: unexpected start state {out['accounts']}")
    return dict(out)


GRAPH_PASSES = ("hierarchy", "properties", "edges")
GRAPH_GROUP = 4  # chapters per request: well inside Cloud Run's 600 s request timeout


def graph(call: Call, auth: dict[str, str], subject: str, step: str, cap: str = "1") -> Any:
    """B10: one pass of the concept graph for one subject, in requests of four chapters, so
    no request runs long; a budget stop or outage ends the run (it is safe to run again:
    approved and pending chapters are skipped). Returns the subject's report."""
    if step not in GRAPH_PASSES:
        raise SmokeFailed(f"graph: the pass is one of {', '.join(GRAPH_PASSES)}, not {step!r}")
    path = f"/v1/graph/{subject}"
    report = expect(call("GET", path, None, auth), 200, "graph report")
    chapters = [c["chapter_id"] for c in report["chapters"]]
    groups = (
        [None]
        if step == "properties"
        else [chapters[i : i + GRAPH_GROUP] for i in range(0, len(chapters), GRAPH_GROUP)]
    )
    for group in groups:
        body: dict[str, Any] = {"run_cap_usd": cap}
        if group is not None:
            body["chapters"] = group
        reply = call("POST", f"{path}/{step}", body, auth)
        if reply.status != 200:
            say(f"graph {step}", status=reply.status, body=reply.body)
            raise SmokeFailed(f"graph {step}: {reply.status} {reply.body}")
        for s in reply.body["steps"]:
            say(
                f"graph {step}",
                entity=s["entity_id"],
                status=s["status"],
                reason=s["reason"],
                attempts=s["attempts"],
                cost_usd=s["cost_usd"],
                flags=sorted({f["code"] for f in s["flags"]}),
            )
    report = expect(call("GET", path, None, auth), 200, "graph report")
    return report


def graph_lock(call: Call, auth: dict[str, str], subject: str) -> Any:
    """B10: the P1 gate, then the manifest lock. Locking an already locked subject is not an
    error; a refusal (409 `gate_not_met`) prints every unmet condition and fails."""
    reply = call("POST", f"/v1/graph/{subject}/lock", None, auth)
    if reply.status != 200:
        say("graph lock", status=reply.status, body=reply.body)
        raise SmokeFailed(f"graph lock: {reply.status} {reply.body}")
    report = reply.body
    say(
        "graph lock",
        subject=subject,
        locked=report["locked"],
        concepts=report["concepts"],
        edges=report["edges"],
        ext_nodes=report["ext_nodes"],
    )
    return report


def paper(call: Call, auth: dict[str, str], uri: str) -> str:
    """B12: import a paper from the bucket (the same file again is not an error), then parse
    and validate it; returns its id."""
    reply = call("POST", "/v1/papers/import", {"uri": uri}, auth)
    if reply.status not in (200, 201):
        expect(reply, 201, "paper import")
    found = expect(reply, reply.status, "paper import")
    paper_id = str(found["paper_id"])
    expect(call("POST", f"/v1/papers/{paper_id}/parse", None, auth), 200, "paper parse")
    checked = expect(call("POST", f"/v1/papers/{paper_id}/validate", None, auth), 200, "validate")
    if checked["paper"]["state"] != "valid":
        raise SmokeFailed(
            f"{paper_id} is {checked['paper']['state']}: {checked['paper']['issues']}"
        )
    return paper_id


ROUNDS = 8  # requests per subject while it comes back `partial` (each within the API's budget)
# The job is stopped at 600 s, and a request can take ~170 s: no new request after this.
JOB_BUDGET_S = 380.0


def transcribe(
    call: Call,
    auth: dict[str, str],
    paper_id: str,
    cap: str = "1",
    clock: Callable[[], float] = time.monotonic,
) -> Any:
    """B12: one subject per request, so no request runs long; a subject already pending or
    approved is skipped, and one that comes back `partial` (the API's time budget ran out) is
    asked again: finished calls replay from the cache, so each request carries on. Prints each
    request's chunks, then the subjects' states. The cap applies to each request. Once the
    job's own budget is spent it stops and says to execute the job again, which carries on."""
    path = f"/v1/papers/{paper_id}"
    stop = clock() + JOB_BUDGET_S
    for subject in ("Mathematics", "Physics", "Chemistry"):
        for _ in range(ROUNDS):
            if clock() >= stop:
                raise SmokeFailed(
                    f"transcribe {subject}: out of job time; execute the job again to carry on"
                )
            if not _transcribe_once(call, auth, path, subject, cap)[0]:
                break
        else:
            raise SmokeFailed(f"transcribe {subject}: still partial after {ROUNDS} requests")
    return expect(call("GET", f"{path}/transcription", None, auth), 200, "transcription")


def _transcribe_once(
    call: Call, auth: dict[str, str], path: str, subject: str, cap: str
) -> tuple[bool, float]:
    """One request for one subject: whether it came back partial, and what it cost."""
    body = {"subjects": [subject], "run_cap_usd": cap}
    reply = call("POST", f"{path}/transcribe", body, auth)
    if reply.status != 200:
        say("transcribe", status=reply.status, body=reply.body)
        raise SmokeFailed(f"transcribe {subject}: {reply.status} {reply.body}")
    for s in reply.body["subjects"]:
        say(
            "transcribe",
            subject=s["subject"],
            status=s["status"],
            reason=s["reason"],
            flagged=s["flagged"],
            failed=s["failed"],
            cost_usd=s["cost_usd"],
            chunks=[(c["label"], c["passed"], c["attempts"]) for c in s["chunks"]],
        )
    subjects = reply.body["subjects"]
    cost = sum(float(s["cost_usd"]) for s in subjects)
    return any(s["status"] == "partial" for s in subjects), cost


def intake(command: str, call: Call, auth: dict[str, str], args: list[str]) -> Any:
    """B13-B16 from the job: each prints its result as one JSON line."""
    from kshitij.ops.corpus import corpus

    if command == "corpus":
        if not args:
            raise SmokeFailed("corpus needs URI...")
        return corpus(call, auth, args)
    if command == "key":
        if len(args) != 1:
            raise SmokeFailed("key needs URI")
        return answer_key(call, auth, args[0])
    if command == "dedupe":
        scope = {"paper_id": args[0]} if args else None
        found = expect(call("POST", "/v1/dedupe/run", scope, auth), 200, "dedupe")
    elif command == "calibrate":
        if not args:
            raise SmokeFailed("calibrate needs PAPER_ID...")
        found = expect(
            call("POST", "/v1/dedupe/calibrate", {"paper_ids": args}, auth), 200, "calibrate"
        )
    else:
        if not 1 <= len(args) <= 3:
            raise SmokeFailed("map needs SUBJECT [PAPER_ID] [CAP]")
        body: dict[str, Any] = {"subject": args[0], "paper_id": args[1] if len(args) > 1 else None}
        if len(args) > 2:
            body["run_cap_usd"] = args[2]
        found = expect(call("POST", "/v1/mapping/run", body, auth), 200, "mapping")
    say(command, **found)
    return found


def answer_key(call: Call, auth: dict[str, str], uri: str) -> Any:
    """B13: NTA's key PDF in the papers bucket onto every valid paper it covers; one line per
    paper (counts, and the question numbers worth a look), then the rest of the key."""
    reply = call("POST", "/v1/answer-keys/import", {"uri": uri}, auth)
    if reply.status != 200:
        say("key", status=reply.status, body=reply.body)
        raise SmokeFailed(f"key: expected 200, got {reply.status}")
    found = reply.body
    for p in found["papers"]:
        r = p["report"]
        say(
            "key",
            paper_id=p["paper_id"],
            status=p["status"],
            version=r["version"],
            matched=len(r["matched"]),
            missing=r["missing"],
            dropped=r["dropped"],
            invalid=r["invalid"],
            joined=r["joined"],
            awaiting_approval=len(r["awaiting"]),
        )
    say(
        "key import",
        source=found["source"],
        lines=found["lines"],
        papers=len(found["papers"]),
        unmatched=found["unmatched"],
        unusual=found["unusual"],
    )
    return found


def layer(
    call: Call, auth: dict[str, str], name: str, scope_id: str, cap: str = "1", fresh: str = ""
) -> Any:
    """B20-B25: one layer (L1-L6, L8, L9, L1B) for the locked concepts at or under a node;
    a line per concept, then the totals. A fourth argument `fresh` calls the model again
    instead of replaying cached answers (v0.42)."""
    if fresh not in ("", "fresh"):
        raise SmokeFailed("layer's fourth argument can only be 'fresh'")
    body: dict[str, Any] = {"scope_id": scope_id, "run_cap_usd": cap}
    if fresh:
        body["fresh"] = True
    reply = call("POST", f"/v1/layers/{name}/generate", body, auth)
    if reply.status != 200:
        say(f"layer {name}", status=reply.status, body=reply.body)
        raise SmokeFailed(f"layer {name}: expected 200, got {reply.status}")
    found = reply.body
    for c in found["concepts"]:
        say(
            f"layer {name}",
            concept_id=c["concept_id"],
            status=c["status"],
            reason=c["reason"],
            item_id=c["item_id"],
            attempts=c["attempts"],
            flags=[f["code"] for f in c["flags"]],
            cost_usd=c["cost_usd"],
        )
    counts: dict[str, int] = {}
    for c in found["concepts"]:
        counts[c["status"]] = counts.get(c["status"], 0) + 1
    say(f"layer {name} run", scope_id=scope_id, concepts=counts, cost_usd=found["cost_usd"])
    return found


def vocabulary(call: Call, auth: dict[str, str], scope_id: str, cap: str = "0.1") -> Any:
    """B22: propose the subject's next vocabulary version from the approved L9 templates at
    or under a node, staged as one `vocabulary` item (faculty approving it is the lock)."""
    reply = call("POST", "/v1/vocabulary/lock", {"scope_id": scope_id, "run_cap_usd": cap}, auth)
    if reply.status != 200:
        say("vocabulary", status=reply.status, body=reply.body)
        raise SmokeFailed(f"vocabulary: expected 200, got {reply.status}")
    found = reply.body
    say(
        "vocabulary",
        subject=found["subject"],
        version=found["version"],
        new_tokens=len(found["new_tokens"]),
        status=found["status"],
        reason=found["reason"],
        item_id=found["item_id"],
        attempts=found["attempts"],
        cost_usd=found["cost_usd"],
    )
    return found


def bakeoff(call: Call, auth: dict[str, str], command: str, args: list[str]) -> Any:
    """B23: the L5 bake-off. `bakeoff SCOPE [CAP]` runs both arms (blind: a line per label, no
    model named); `bakeoff-score RUN`, `bakeoff-promote RUN` and `bakeoff-recall RUN` score
    it by its rule, stage the chosen arm as layer_l5 items, and match the golden set;
    `legacy URI SUBJECT SCOPE` loads the old bank from a CSV in the papers bucket. Read-only:
    `bakeoff-runs SCOPE` lists runs, `bakeoff-read RUN` shows one; `bakeoff-void RUN REASON`
    withdraws a run's pending blind items."""
    method = "POST"
    body: dict[str, Any] | None
    if command == "bakeoff-runs":
        if len(args) != 1:
            raise SmokeFailed("bakeoff-runs needs SCOPE_ID")
        method, body, path = "GET", None, f"/v1/l5/bakeoff?scope_id={args[0]}"
    elif command == "bakeoff-read":
        if len(args) != 1:
            raise SmokeFailed("bakeoff-read needs RUN_ID")
        method, body, path = "GET", None, f"/v1/l5/bakeoff/{args[0]}"
    elif command == "bakeoff-void":
        if len(args) != 2:
            raise SmokeFailed("bakeoff-void needs RUN_ID REASON")
        body, path = {"reason": args[1]}, f"/v1/l5/bakeoff/{args[0]}/void"
    elif command == "bakeoff":
        if len(args) not in (1, 2):
            raise SmokeFailed("bakeoff needs SCOPE_ID [CAP]")
        body = {"scope_id": args[0]}
        if len(args) == 2:
            body["run_cap_usd"] = args[1]
        path = "/v1/l5/bakeoff"
    elif command == "legacy":
        if len(args) != 3:
            raise SmokeFailed("legacy needs URI SUBJECT SCOPE_ID")
        body, path = (
            dict(zip(("uri", "subject", "scope_id"), args, strict=True)),
            "/v1/eval/legacy-bank/import",
        )
    else:
        if len(args) != 1:
            raise SmokeFailed(f"{command} needs RUN_ID")
        body, path = {}, f"/v1/l5/bakeoff/{args[0]}/{command.removeprefix('bakeoff-')}"
    reply = call(method, path, body, auth)
    if reply.status != 200:
        say(command, status=reply.status, body=reply.body)
        raise SmokeFailed(f"{command}: expected 200, got {reply.status}")
    found = reply.body
    if command == "bakeoff-runs":
        for r in found:
            say(command, **r)
    elif command == "bakeoff":
        for a in found["arms"]:
            say("bakeoff", **a)
        say("bakeoff run", run_id=found["run_id"], arms=len(found["arms"]),
            cost_usd=found["cost_usd"])  # fmt: skip
    else:
        say(command, **found)
    return found


def http(base: str, timeout: float = 30) -> Call:  # pragma: no cover - exercised live by the job
    import requests

    session = requests.Session()

    def call(method: str, path: str, body: dict[str, Any] | None, headers: dict[str, str]) -> Reply:
        response = session.request(method, base + path, json=body, headers=headers, timeout=timeout)
        try:
            payload: Any = response.json()
        except ValueError:
            payload = response.text
        return Reply(response.status_code, payload, dict(response.headers))

    return call


def id_token(audience: str) -> str:  # pragma: no cover - needs the metadata server
    import google.auth.transport.requests
    import google.oauth2.id_token

    token: str = google.oauth2.id_token.fetch_id_token(  # type: ignore[no-untyped-call]
        google.auth.transport.requests.Request(), audience
    )
    return token


def cards(call: Call, auth: dict[str, str], command: str, args: list[str]) -> Any:
    """B24-B25: `match SCOPE [CAP] [fresh]` matches past-paper options, a line per question
    (`fresh` calls the model again instead of replaying a cached answer);
    `compile SCOPE VERSION` compiles a draft release; `key-checks SCOPE` reports the L8 key
    verifier."""
    if command == "match":
        if len(args) not in (1, 2, 3) or args[2:] not in ([], ["fresh"]):
            raise SmokeFailed("match needs SCOPE_ID [CAP] [fresh]")
        body: dict[str, Any] = {
            "scope_id": args[0],
            "run_cap_usd": args[1] if len(args) > 1 else "1",
        }
        if args[2:] == ["fresh"]:
            body["fresh"] = True
        found = expect(call("POST", "/v1/content/match", body, auth), 200, "match")
        counts: dict[str, int] = {}
        for q in found["questions"]:
            counts[q["status"]] = counts.get(q["status"], 0) + 1
            say("match", question_id=q["question_id"], status=q["status"], reason=q["reason"],
                item_id=q["item_id"], cost_usd=q["cost_usd"])  # fmt: skip
        say("match run", run_id=found["run_id"], questions=counts, cost_usd=found["cost_usd"])
        return found
    if command == "compile":
        if len(args) != 2:
            raise SmokeFailed("compile needs SCOPE_ID VERSION_ID")
        body = {"scope_id": args[0], "version_id": args[1]}
        found = expect(call("POST", "/v1/content/compile", body, auth), 200, "compile")
        say("compile", version_id=found["version_id"], item_id=found["item_id"],
            summary=found["summary"])  # fmt: skip
        return found
    if len(args) != 1:
        raise SmokeFailed("key-checks needs SCOPE_ID")
    found = expect(call("GET", f"/v1/content/key-checks?scope_id={args[0]}", None, auth), 200,
                   "key-checks")  # fmt: skip
    say("key-checks", **found)
    return found


def flags(call: Call, auth: dict[str, str], kind: str) -> list[dict[str, Any]]:
    """Read only: every pending item of a review kind, with its flags in full (a line per
    flag), so a live run's flags can be read without the Studio."""
    reply = call("GET", f"/v1/review/items?kind={kind}&state=pending&limit=200", None, auth)
    found = expect_quiet(reply, "flags")
    for i in found["items"]:
        for f in i["flags"]:
            say("flag", concept_id=i["concept_id"], item_id=i["item_id"], code=f.get("code"),
                field=f.get("field"), message=f.get("message"))  # fmt: skip
    say("flags run", kind=kind, items=len(found["items"]),
        flags=sum(len(i["flags"]) for i in found["items"]))  # fmt: skip
    return list(found["items"])


def record(call: Call, auth: dict[str, str], command: str, layer: str, concept: str) -> Any:
    """v0.50: `read` prints a concept's approved layer record (read only); `revise` stages it
    again for faculty to correct, and prints the item."""
    path = f"/v1/layers/{quote(layer, safe='')}/{quote(concept, safe='')}"
    if command == "read":
        found = expect(call("GET", path, None, auth), 200, "read")
        say("read", layer=layer, concept_id=concept, state=found["state"],
            approved_by=found["approved_by"], approved_at=found["approved_at"],
            record=found["record"])  # fmt: skip
        return found
    found = expect(call("POST", path + "/revise", None, auth), 200, "revise")
    for c in found["concepts"]:
        say("revise", layer=layer, concept_id=c["concept_id"], status=c["status"],
            item_id=c["item_id"], cost_usd=c["cost_usd"])  # fmt: skip
    return found


def explain(call: Call, auth: dict[str, str], entity: str) -> dict[str, Any]:
    """Read only: `/v1/decisions/explain` for one record (baseline §3, Demo 2): a line per
    decision in its chain, a line per record with its calls and cost, then the total."""
    reply = call("GET", "/v1/decisions/explain?entity=" + quote(entity, safe=""), None, auth)
    found = expect_quiet(reply, "explain")
    for d in found["decisions"]:
        decision = d["decision"]
        say("decision", depth=d["depth"], kind=decision["kind"],
            entity=f"{decision['entity_type']}:{decision['entity_id']}",
            outcome=decision["outcome"], actor=decision["actor"],
            prompt_version=decision["prompt_version"], at=decision["created_at"])  # fmt: skip
    for e in found["entities"]:
        say("entity", entity=f"{e['entity_type']}:{e['entity_id']}", depth=e["depth"],
            calls=e["calls"], cost_usd=e["cost_usd"])  # fmt: skip
    say("explain run", entity=entity, decisions=len(found["decisions"]),
        records=len(found["entities"]), cost_usd=found["cost_usd"],
        truncated=found["truncated"], unreadable=found["unreadable_refs"])  # fmt: skip
    return dict(found)


def expect_quiet(reply: Reply, step: str) -> Any:
    """`expect` without echoing the body (a queue page is large)."""
    if reply.status != 200:
        say(step, status=reply.status, body=reply.body)
        raise SmokeFailed(f"{step}: expected 200, got {reply.status}")
    return reply.body


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - the job's entry point
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=[
            "smoke",
            "demo",
            "demo-reset",
            "graph",
            "graph-lock",
            "paper",
            "transcribe",
            "corpus",
            "key",
            "dedupe",
            "calibrate",
            "map",
            "layer",
            "vocabulary",
            "bakeoff",
            "bakeoff-score",
            "bakeoff-promote",
            "bakeoff-recall",
            "bakeoff-runs",
            "bakeoff-read",
            "bakeoff-void",
            "legacy",
            "explain",
            "read",
            "revise",
            "match",
            "compile",
            "key-checks",
            "flags",
        ],
    )
    parser.add_argument(
        "graph", nargs="*", help="graph: SUBJECT PASS [CAP]; paper: URI; transcribe: ID [CAP]"
    )
    args = parser.parse_args(argv)
    base = os.environ["API_URL"].rstrip("/")
    auth = {"Authorization": f"Bearer {id_token(base)}"}
    try:
        if args.command == "smoke":
            target = os.environ.get("API_TARGET", base)
            smoke(http(target), auth, os.environ.get("SMOKE_CONCEPT", "MAT.CONICS"))
            if chat := os.environ.get("CHAT_URL", "").rstrip("/"):
                target = os.environ.get("CHAT_TARGET", chat)
                tutor(http(target), {"Authorization": f"Bearer {id_token(chat)}"})
            if site := os.environ.get("WEB_TARGET"):
                web(http(site))
        elif args.command == "demo-reset":
            demo_reset(http(base), auth)
        elif args.command == "graph":
            if len(args.graph) not in (2, 3):
                raise SmokeFailed("graph needs SUBJECT PASS [CAP]")
            graph(http(base, timeout=590), auth, *args.graph)
        elif args.command == "graph-lock":
            if len(args.graph) != 1:
                raise SmokeFailed("graph-lock needs SUBJECT")
            graph_lock(http(base, timeout=590), auth, args.graph[0])
        elif args.command == "paper":
            if len(args.graph) != 1:
                raise SmokeFailed("paper needs URI")
            paper(http(base, timeout=120), auth, args.graph[0])
        elif args.command in ("corpus", "key", "dedupe", "calibrate", "map"):
            intake(args.command, http(base, timeout=590), auth, args.graph)
        elif args.command == "layer":
            if len(args.graph) not in (2, 3, 4):
                raise SmokeFailed("layer needs LAYER SCOPE_ID [CAP] [fresh]")
            layer(http(base, timeout=590), auth, *args.graph)
        elif args.command == "vocabulary":
            if len(args.graph) not in (1, 2):
                raise SmokeFailed("vocabulary needs SCOPE_ID [CAP]")
            vocabulary(http(base, timeout=590), auth, *args.graph)
        elif args.command.startswith("bakeoff") or args.command == "legacy":
            bakeoff(http(base, timeout=590), auth, args.command, args.graph)
        elif args.command == "flags":
            if len(args.graph) != 1:
                raise SmokeFailed("flags needs KIND")
            flags(http(base, timeout=120), auth, args.graph[0])
        elif args.command in ("read", "revise"):
            if len(args.graph) != 2:
                raise SmokeFailed(f"{args.command} needs LAYER CONCEPT_ID")
            record(http(base, timeout=120), auth, args.command, *args.graph)
        elif args.command == "explain":
            if len(args.graph) != 1:
                raise SmokeFailed("explain needs ENTITY")
            explain(http(base, timeout=120), auth, args.graph[0])
        elif args.command in ("match", "compile", "key-checks"):
            cards(http(base, timeout=590), auth, args.command, args.graph)
        elif args.command == "transcribe":
            if len(args.graph) not in (1, 2):
                raise SmokeFailed("transcribe needs PAPER_ID [CAP]")
            transcribe(http(base, timeout=590), auth, *args.graph)
        else:
            demo(http(base), auth)
    except SmokeFailed as exc:
        say("failed", reason=str(exc))
        return 1
    say(f"{args.command}: ok")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
