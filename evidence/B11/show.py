"""Prints one line per paper response for the B11 demo transcript (runs on Python 3.9+)."""

import json
import sys

d = json.load(sys.stdin)
p = d.get("paper", d)
if "paper_id" not in p:
    print(d)
    raise SystemExit
subjects = ", ".join(f"{s['subject']} {s['mcq']}+{s['numeric']}" for s in p["by_subject"])
issues = [i["code"] + ": " + i["message"] for i in p["issues"]]
print(
    p["paper_id"],
    p["state"],
    f"pages={p['pages']}",
    f"questions={p['questions']}",
    subjects or "-",
    issues or "no issues",
)
