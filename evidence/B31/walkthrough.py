"""B31 exit walkthrough against the running image: the trajectory, every event, the split
rules, a chapter test counting at finish, and probe refusals.

    PYTHONPATH=. uv run python evidence/B31/walkthrough.py http://localhost:8180 .dev-auth

demo.sh links FIX.MIS.FUNC_DOMAIN.04 to a second concept and moves FIX.MIS.FUNC_DOMAIN.03 to
another concept before the API starts, so both split rules can be seen on the fixture.
Tokens are minted here and never printed. Each line is one step and what came back.
"""

import json
import sys
import uuid
from pathlib import Path
from typing import Any

import httpx

from tools import dev_token

DOMAIN = "FIX.MAT.FUNC.DOMAIN"
# (alpha, beta, gap probability, confirmed) after each step of the trajectory (decision 1).
EXPECTED = [
    (2.0, 1.0, 0.6667, False),
    (3.0, 1.0, 0.75, True),
    (3.0, 2.0, 0.6, True),
    (3.0, 3.0, 0.5, True),
    (3.0, 4.0, 0.4286, True),
    (3.0, 5.0, 0.375, True),
    (3.0, 6.0, 0.3333, False),
]


def main(base: str, keys: Path) -> int:
    client = httpx.Client(base_url=base, timeout=10)
    mismatches = 0

    def auth(uid: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {dev_token.mint(keys, uid, 'local-dev')}"}

    def say(step: str, **fields: Any) -> None:
        print(json.dumps({"step": step, **fields}))

    def answer(uid: str, **body: object) -> dict[str, Any]:
        headers = {**auth(uid), "Idempotency-Key": uuid.uuid4().hex}
        r = client.post("/v1/answers", json=body, headers=headers)
        assert r.status_code == 201, r.text  # noqa: S101
        return dict(r.json())

    def probe(
        uid: str, wrong: dict[str, Any], label: str, key: str | None = None
    ) -> httpx.Response:
        headers = {**auth(uid), "Idempotency-Key": key or uuid.uuid4().hex}
        return client.post(
            f"/v1/probes/{wrong['card']['probe']['probe_id']}/answer",
            json={"answer_id": wrong["answer_id"], "option_label": label},
            headers=headers,
        )

    def gaps(uid: str, **params: Any) -> dict[str, Any]:
        r = client.get("/v1/me/gaps", params=params, headers=auth(uid))
        return {g["concept_id"]: g for g in r.json()["gaps"]}

    def short(g: dict[str, Any] | None) -> dict[str, Any] | None:
        if g is None:
            return None
        keep = ("alpha", "beta", "gap_probability", "confirmed", "attempts")
        return {k: g[k] for k in keep}

    say("readyz", body=client.get("/readyz").json())

    # 1. The trajectory: wrong answer, wrong probe, then five right answers (student A).
    wrong = answer("student-a", question_id="FIX_Q01", option_label="B")
    steps: list[tuple[str, Any]] = [("wrong answer FIX_Q01 B (misconception)", None)]
    got = [gaps("student-a")[DOMAIN]]
    p = probe("student-a", wrong, "A").json()
    steps.append((f"probe {wrong['card']['probe']['probe_id']} answered A (key B)", p))
    got.append(gaps("student-a")[DOMAIN])
    for qid in ("FIX_Q02", "FIX_Q03", "FIX_Q04", "FIX_Q05", "FIX_Q06"):
        answer("student-a", question_id=qid, option_label="A")
        steps.append((f"right answer {qid} A", None))
        got.append(gaps("student-a")[DOMAIN])
    for (label, _), g, want in zip(steps, got, EXPECTED, strict=True):
        actual = (g["alpha"], g["beta"], g["gap_probability"], g["confirmed"])
        mismatches += actual != want
        say(
            "trajectory",
            event=label,
            alpha=g["alpha"],
            beta=g["beta"],
            gap_probability=g["gap_probability"],
            confirmed=g["confirmed"],
            expected=list(want),
            matches=actual == want,
        )
    trail = gaps("student-a", evidence=10)[DOMAIN]["evidence"]
    say(
        "evidence behind it, oldest first",
        rows=[
            [e["event"], e["weight"], e["gap_before"], e["gap_after"], e["confirmed_after"]]
            for e in reversed(trail)
        ],
    )

    # 2. A slip moves nothing; a fallback moves half; a right probe moves towards no gap.
    answer("student-b", question_id="FIX_Q01", option_label="D")
    say("slip FIX_Q01 D (student B)", gap=short(gaps("student-b").get(DOMAIN)))
    fallback = answer("student-b", question_id="FIX_Q02", option_label="D")
    say(
        "unmapped option FIX_Q02 D",
        card_type=fallback["card"]["card_type"],
        gap=short(gaps("student-b")[DOMAIN]),
    )
    right = probe("student-b", fallback, fallback["card"]["probe"]["correct_label"]).json()
    say("its probe answered right", is_correct=right["is_correct"], gap=short(right["gaps"][0]))

    # 3. The split rules (doc 15 §5.1a), on the links demo.sh set.
    cross = answer("student-c", question_id="FIX_Q04", option_label="B")
    say(
        "cross-concept misconception FIX.MIS.FUNC_DOMAIN.04 (FIX_Q04 B)",
        misconception=cross["card"]["misconception_id"],
        gaps={c: short(g) for c, g in gaps("student-c").items()},
    )
    support = answer("student-d", question_id="FIX_Q01", option_label="C")
    say(
        "supporting-concept misconception FIX.MIS.FUNC_DOMAIN.03 (FIX_Q01 C)",
        misconception=support["card"]["misconception_id"],
        gaps={c: short(g) for c, g in gaps("student-d").items()},
    )

    # 4. A chapter test counts once, when it is finished.
    test = client.post(
        "/v1/chapter-tests",
        json={"chapter_id": "FIX.MAT.FUNC", "size": 5},
        headers=auth("student-e"),
    ).json()
    for q in test["questions"][:3]:
        kind = q["question"]["question_type"]
        body = {"numeric_answer": "0"} if kind == "numeric" else {"option_label": "B"}
        answer(
            "student-e",
            question_id=q["question"]["question_id"],
            chapter_test_id=test["test_id"],
            **body,
        )
    say("3 answers in an open test", gaps=gaps("student-e"))
    for n in (1, 2):
        client.post(f"/v1/chapter-tests/{test['test_id']}/finish", headers=auth("student-e"))
        say(f"finish #{n}", gap=short(gaps("student-e").get(DOMAIN)))

    # 5. Probe refusals.
    again = probe("student-a", wrong, "B")
    say("second probe answer", status=again.status_code, code=again.json().get("code"))
    theirs = probe("student-b", wrong, "A")
    say("student B probes A's answer", status=theirs.status_code, code=theirs.json().get("code"))
    say("student B reads gaps", concepts=sorted(gaps("student-b")))
    say("trajectory mismatches", count=mismatches)
    return 1 if mismatches else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], Path(sys.argv[2])))
