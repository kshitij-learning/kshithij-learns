"""B23 without a database: the L5 contract's checks, the blind verdicts, the scoring rule
fixed before the run, and the old-bank CSV."""

from decimal import Decimal
from typing import Any

import pytest

from kshitij.layers import l5
from kshitij.layers.bakeoff import parse_legacy, recall_of, score, validate_arm, verdicts
from kshitij.layers.specs import LayerError

CID = "MAT.C.T.A"


def record(statement: str = "The student keeps the inequality sign after multiplying by a "
           "negative number.", **over: Any) -> dict[str, Any]:  # fmt: skip
    return {
        "statement": statement,
        "correct_conception": "Multiplying by a negative quantity always reverses the sign.",
        "why_held": "Earlier algebra only used positive multipliers.",
        "symptom": "Gives the complement of the right interval.",
        "paper_evidence": [],
        "remediation": "Have the student test a point from each interval.",
        "student_friendly_explanation": "When you multiply by a negative number, flip the sign.",
        "trigger_features": ["domain_condition"],
        "severity": "High",
        **over,
    }


def payload(*records: dict[str, Any], **over: Any) -> dict[str, Any]:
    return {"concept_id": CID, "misconceptions": list(records) or [record()],
            "vocabulary_gaps": [], **over}  # fmt: skip


def broken(data: dict[str, Any], **kw: Any) -> list[str]:
    return [v.rule for rule in l5.rules_for(CID, **kw) for v in rule(data)]


def test_a_sound_record_passes_every_check() -> None:
    assert broken(payload(), locked={"domain_condition"}, version=1, allowed=set()) == []
    assert l5.misconception_id(CID, 0) == "MIS.MAT.C.T.A.01"


def test_the_correct_conception_must_contradict_the_statement() -> None:
    same = record(correct_conception="The student keeps the inequality sign after "
                  "multiplying by a negative number.")  # fmt: skip
    assert broken(payload(same)) == ["contrasts"]


def test_two_records_may_not_state_the_same_belief() -> None:
    twin = record("the student keeps the inequality sign after multiplying by a negative number")
    assert broken(payload(record(), twin)) == ["distinct"]


def test_tokens_come_from_the_lock_and_evidence_from_the_concepts_keyed_questions() -> None:
    data = payload(
        record(trigger_features=["made_up", "made_up"], paper_evidence=["Q9", "Q1", "Q1"])
    )
    found = [
        v.text() for rule in l5.rules_for(CID, {"domain_condition"}, 2, {"Q1"}) for v in rule(data)
    ]
    assert any("'made_up' is not in locked vocabulary v2" in f for f in found)
    assert any("lists a token twice" in f for f in found)
    assert any("'Q9' is not a keyed past question of this concept" in f for f in found)
    assert any("cites a question twice" in f for f in found)


def test_concept_and_gaps_are_checked() -> None:
    assert broken(payload(vocabulary_gaps=["short"]) | {"concept_id": "MAT.X"}) == [
        "concept_named",
        "gaps_named",
    ]


def test_a_blind_edit_is_checked_like_the_model_output() -> None:
    assert validate_arm({"arm": "A", **payload()}) == []
    assert validate_arm({"arm": "C", **payload()})  # the label stays A or B
    assert "contrasts" in " ".join(
        validate_arm({"arm": "A", **payload(record(correct_conception=record()["statement"]))})
    )


def test_verdicts_follow_what_the_reviewer_kept() -> None:
    a, b, c = (record(s) for s in (
        "The student takes the log argument to be non-negative rather than positive.",
        "The student accepts a base of one for a logarithm.",
        "The student forgets that the square root needs a non-negative radicand.",
    ))  # fmt: skip
    reworded = dict(b, statement="The student accepts one as the base of a logarithm.")
    added = record("The student squares both sides and keeps every root as a solution.")
    assert verdicts([a, b, c], [a, b, c]) == ["accept"] * 3
    assert verdicts([a, b, c], None) == ["reject"] * 3
    assert verdicts([a, b, c], [reworded, a, added]) == ["accept", "edit", "reject", "added"]


def rows(tier: str, status: str, judged: list[str], concept: str = CID) -> tuple[Any, ...]:
    return (concept, tier, status, judged, Decimal("0.01"))


def test_flash_is_chosen_within_ten_points() -> None:
    report = score([rows("reason", "staged", ["accept", "edit", "reject"]),
                    rows("author", "staged", ["accept", "accept", "reject"])], None)  # fmt: skip
    assert (report["reason"]["accept_rate"], report["author"]["accept_rate"]) == (0.667, 0.667)
    assert report["chosen_tier"] == "reason"
    assert report["why"] == "Flash is not more than 10 points below Argon"


def test_argon_is_chosen_when_flash_trails_or_misses_the_golden_set() -> None:
    trailing = score([rows("reason", "staged", ["accept", "reject", "reject"]),
                      rows("reason", "human", [], "MAT.C.T.B"),
                      rows("author", "staged", ["accept", "accept", "added"])], None)  # fmt: skip
    assert trailing["chosen_tier"] == "author"
    assert trailing["reason"]["failed_checks"] == ["MAT.C.T.B"]
    assert trailing["author"]["added"] == 1
    missed = score([rows("reason", "staged", ["accept"]), rows("author", "staged", ["accept"])],
                   {"author_only": ["OLD.7"]})  # fmt: skip
    assert missed["chosen_tier"] == "author"
    assert "OLD.7" in missed["why"]


def test_recall_counts_each_arm() -> None:
    hit = {"statement": "s", "similarity": 0.9}
    found = recall_of([
        {"legacy_id": "1", "legacy": "x", "reason": hit, "author": hit},
        {"legacy_id": "2", "legacy": "y", "reason": None, "author": hit},
        {"legacy_id": "3", "legacy": "z", "reason": None, "author": None},
    ])  # fmt: skip
    assert found["reason"] == {"recovered": 1, "recall": 0.333}
    assert found["author"] == {"recovered": 2, "recall": 0.667}
    assert (found["author_only"], found["reason_only"]) == (["2"], [])


def test_the_old_bank_csv() -> None:
    data = (
        b"\xef\xbb\xbflegacy_id,old_node,statement,correct_conception,faculty_approved\n"
        b"OLD.1,MAT.CON.1,Takes e > 1 for an ellipse.,e < 1 for an ellipse.,yes\n"
        b"OLD.2,,Swaps a and b.,,\n"
    )
    found = parse_legacy(data)
    assert [(r["legacy_id"], r["old_node"], r["faculty_approved"]) for r in found] == [
        ("OLD.1", "MAT.CON.1", True),
        ("OLD.2", None, None),
    ]
    bad = {
        b"id,text\nOLD.1,x\n": "legacy_id and statement columns",
        b"legacy_id,statement\nOLD.1,\n": "line 2",
        b"legacy_id,statement\nOLD.1,a\nOLD.1,b\n": "repeats",
        b"legacy_id,statement,faculty_approved\nOLD.1,a,maybe\n": "true, false or blank",
        b"legacy_id,statement\n": "no records",
        b"\xff\xfe": "UTF-8",
    }
    for raw, message in bad.items():
        with pytest.raises(LayerError, match=message):
            parse_legacy(raw)
