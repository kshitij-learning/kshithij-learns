"""Corpus load (baseline §15.5 B16): every available paper through B11-B15, with a report.

No new logic: a run calls the same routes as the bricks, in order, for each paper:

1. import, parse and validate (B11);
2. transcribe each subject (B12; a `partial` subject is asked again, and a subject waiting
   for faculty is left waiting);
3. the answer key (B13): read only; a paper without one stays `pending` and is excluded
   from L5;
4. hash, embed and flag duplicates among the approved questions (B14);
5. map the pilot subject onto its locked graph (B15), or note that the graph is not locked.

A paper that fails is reported and the run moves on to the next; running the job again
resumes, since every stage skips work already done. The job is stopped at 600 s, so the run
starts nothing new after JOB_BUDGET_S and says to execute the job again.
"""

import time
from collections.abc import Callable
from typing import Any

from kshitij.ops.smoke import JOB_BUDGET_S, Call, SmokeFailed, _transcribe_once, expect, paper, say

SUBJECTS = ("Mathematics", "Physics", "Chemistry")
L5_DEPTH = 10  # fewer papers than this puts L5 depth at risk (B16 exit)


class OutOfTime(SmokeFailed):
    pass


def corpus(
    call: Call,
    auth: dict[str, str],
    uris: list[str],
    pilot: str = "Mathematics",
    cap: str = "1",
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    stop = clock() + JOB_BUDGET_S

    def check_time() -> None:
        if clock() >= stop:
            raise OutOfTime("out of job time; execute the job again to carry on")

    papers = []
    for uri in uris:
        check_time()
        entry: dict[str, Any] = {"uri": uri}
        try:
            entry |= _one(call, auth, uri, pilot, cap, check_time)
        except OutOfTime:
            say("corpus", **entry, stopped="out of job time")
            raise
        except SmokeFailed as exc:
            entry["failed"] = str(exc)
        say("corpus", **entry)
        papers.append(entry)
    loaded = [p for p in papers if "failed" not in p]
    depth = _valid_papers(call, auth)
    report = {
        "papers": len(papers),
        "loaded": len(loaded),
        "failed": [p["uri"] for p in papers if "failed" in p],
        "keyed": sum(1 for p in loaded if p["key"] != "none"),
        "approved_questions": sum(p["approved"] for p in loaded),
        "awaiting_review": sorted({s for p in loaded for s in p["awaiting_review"]}),
        "cost_usd": str(sum(float(p["cost_usd"]) for p in loaded)),
        "corpus_papers": depth,
        "risk": (
            f"only {depth} papers in the corpus: L5 depth is at risk before B23"
            if depth < L5_DEPTH
            else ""
        ),
    }
    say("corpus report", **report)
    return report


def _valid_papers(call: Call, auth: dict[str, str]) -> int:
    """Every valid paper in the corpus, not only this run's: L5 depth counts them all (seen
    live on 7 Dec, when a run over one new paper reported "only 1 papers")."""
    count, cursor = 0, ""
    while True:
        path = "/v1/papers?limit=200" + (f"&cursor={cursor}" if cursor else "")
        reply = call("GET", path, None, auth)  # not logged: one line per paper is enough
        if reply.status != 200:
            raise SmokeFailed(f"papers: expected 200, got {reply.status}")
        page = reply.body
        count += sum(1 for p in page["papers"] if p["state"] == "valid")
        if not (cursor := page["next_cursor"] or ""):
            return count


def _one(
    call: Call,
    auth: dict[str, str],
    uri: str,
    pilot: str,
    cap: str,
    check_time: Callable[[], None],
) -> dict[str, Any]:
    paper_id = paper(call, auth, uri)
    path = f"/v1/papers/{paper_id}"
    cost = 0.0
    for subject in SUBJECTS:
        while True:
            check_time()
            partial, spent = _transcribe_once(call, auth, path, subject, cap)
            cost += spent
            if not partial:
                break
    states = expect(call("GET", f"{path}/transcription", None, auth), 200, "transcription")
    awaiting = [f"{paper_id}:{s['subject']}" for s in states["subjects"] if s["state"] == "pending"]
    key = call("GET", f"{path}/answer-key", None, auth)
    if key.status == 200:
        key_state = f"version {key.body['version']}: {len(key.body['matched'])} matched"
    elif key.status == 404:
        key_state = "none"  # the paper's questions stay `pending` and out of L5
    else:
        raise SmokeFailed(f"answer key: {key.status} {key.body}")
    check_time()
    dupes = expect(call("POST", "/v1/dedupe/run", {"paper_id": paper_id}, auth), 200, "dedupe")
    cost += float(dupes["cost_usd"])
    approved = dupes["questions"]
    check_time()
    mapped = call(
        "POST",
        "/v1/mapping/run",
        {"subject": pilot, "paper_id": paper_id, "run_cap_usd": cap},
        auth,
    )
    if mapped.status == 409:
        mapping = "waiting for the graph lock"
    else:
        body = expect(mapped, 200, "mapping")
        cost += float(body["cost_usd"])
        mapping = f"{len(body['mapped'])} mapped, {body['skipped']} already mapped"
    return {
        "paper_id": paper_id,
        "transcription": {s["subject"]: s["state"] for s in states["subjects"]},
        "awaiting_review": awaiting,
        "key": key_state,
        "approved": approved,
        "duplicates": {"exact": len(dupes["exact"]), "near": len(dupes["near"])},
        "mapping": mapping,
        "cost_usd": f"{cost:.6f}",
    }
