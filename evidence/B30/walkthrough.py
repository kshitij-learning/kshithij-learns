"""B30 exit walkthrough against the running image: every card type, the right-answer path,
numeric marking, a report read back, isolation between two students and a chapter test.

    uv run python evidence/B30/walkthrough.py http://localhost:8180 .dev-auth

Tokens are minted here and never printed. Each line is one request and what came back.
"""

import json
import sys
import uuid
from pathlib import Path
from typing import Any

import httpx

from kshitij.content import fixture
from tools import dev_token

CHAPTER = "FIX.MAT.FUNC"


def main(base: str, keys: Path) -> int:
    client = httpx.Client(base_url=base, timeout=10)

    def auth(uid: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {dev_token.mint(keys, uid, 'local-dev')}"}

    def show(label: str, response: httpx.Response, **fields: Any) -> Any:
        body = response.json()
        line = {"step": label, "status": response.status_code, **fields}
        if "x-content-version" in response.headers:
            line["content_version"] = response.headers["x-content-version"]
        line["server_timing"] = response.headers.get("server-timing")
        print(json.dumps(line))
        return body

    def answer(uid: str, key: str | None = None, **body: object) -> httpx.Response:
        headers = {**auth(uid), "Idempotency-Key": key or uuid.uuid4().hex}
        return client.post("/v1/answers", json=body, headers=headers)

    def summary(body: dict[str, Any]) -> dict[str, Any]:
        card = body.get("card") or {}
        return {
            "answer_id": body.get("answer_id"),
            "is_correct": body.get("is_correct"),
            "correct_answer": body.get("correct_answer"),
            "card_type": card.get("card_type"),
            "misconception_id": card.get("misconception_id"),
            "reason": card.get("reason"),
            "approved_by": (card.get("provenance") or {}).get("approved_by"),
        }

    show("readyz", client.get("/readyz"), body=client.get("/readyz").json())
    served = client.get(
        "/v1/practice/next", params={"concept_id": CHAPTER}, headers=auth("student-a")
    )
    question = served.json()["question"]
    show(
        "practice next (student A)",
        served,
        question_id=question["question_id"],
        fields=sorted(question),
        options=[o["label"] for o in question["options"]],
        key_in_payload="correct" in served.text,
    )

    built = fixture.check(fixture.read_spec())
    picks = {}
    for b in built:
        picks.setdefault(b.card.card_type if b.option_label else "numeric", b)
    for kind in ("misconception", "execution_slip", "concept_fallback"):
        b = picks[kind]
        body = show(
            f"wrong answer → {kind}",
            r := answer("student-a", question_id=b.question_id, option_label=b.option_label),
            question_id=b.question_id,
            option=b.option_label,
            **summary(r.json()),
        )
    spec = fixture.read_spec()
    right = next(q for q in spec.questions if q.type == "MCQ")
    label = next(o.label for o in right.options if o.correct)
    show(
        "right answer",
        r := answer("student-a", question_id=right.question_id, option_label=label),
        question_id=right.question_id,
        option=label,
        **summary(r.json()),
    )
    show(
        "numeric 5.0 (key 5)",
        r := answer("student-a", question_id="FIX_Q09", numeric_answer="5.0"),
        **summary(r.json()),
    )
    show(
        "numeric 4",
        r := answer("student-a", question_id="FIX_Q09", numeric_answer="4"),
        **summary(r.json()),
    )

    answer_id = body["answer_id"]  # the concept_fallback answer above
    own = client.get(f"/v1/reports/{answer_id}", headers=auth("student-a"))
    show("report, own answer", own, same_as_answer=own.json() == body)
    other = client.get(f"/v1/reports/{answer_id}", headers=auth("student-b"))
    show("report, student B reads A's answer", other, code=other.json().get("code"))

    first = answer("student-a", key="replay-1", question_id="FIX_Q02", option_label="A")
    again = answer("student-a", key="replay-1", question_id="FIX_Q02", option_label="A")
    show(
        "same Idempotency-Key twice",
        again,
        same_answer_id=first.json()["answer_id"] == again.json()["answer_id"],
    )
    show(
        "no Idempotency-Key",
        client.post(
            "/v1/answers",
            json={"question_id": "FIX_Q02", "option_label": "A"},
            headers=auth("student-a"),
        ),
    )
    show(
        "no student role",
        client.get("/v1/practice/next", params={"concept_id": CHAPTER}, headers=auth("nobody")),
    )

    started = client.post(
        "/v1/chapter-tests", json={"chapter_id": CHAPTER, "size": 5}, headers=auth("student-a")
    )
    test = show(
        "chapter test start (size 5)",
        started,
        questions=[q["question"]["question_id"] for q in started.json()["questions"]],
    )
    test_id = test["test_id"]
    for q in test["questions"][:3]:
        kind = q["question"]["question_type"]
        body = {"numeric_answer": "0"} if kind == "numeric" else {"option_label": "A"}
        show(
            "chapter test answer",
            r := answer(
                "student-a",
                question_id=q["question"]["question_id"],
                chapter_test_id=test_id,
                **body,
            ),
            question_id=q["question"]["question_id"],
            is_correct=r.json()["is_correct"],
            card=r.json()["card"],
        )
    hidden = client.get(f"/v1/reports/{r.json()['answer_id']}", headers=auth("student-a"))
    show("report before finish", hidden, code=hidden.json().get("code"))
    show(
        "student B reads A's test",
        client.get(f"/v1/chapter-tests/{test_id}", headers=auth("student-b")),
    )
    done = client.post(f"/v1/chapter-tests/{test_id}/finish", headers=auth("student-a"))
    show(
        "finish",
        done,
        result=done.json()["result"],
        answers=[summary(a) for a in done.json()["answers"]],
    )
    late = answer(
        "student-a",
        question_id=test["questions"][4]["question"]["question_id"],
        chapter_test_id=test_id,
        option_label="A",
    )
    show("answer after finish", late, code=late.json().get("code"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1], Path(sys.argv[2])))
