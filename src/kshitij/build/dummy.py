"""The dummy contract that drives B18's exit (dev, staging and tests only).

A review card with a title and a one-sentence summary. On the fake model (llm/fake.py) the
first answer breaks both rules, the repair fixes the title only, and the escalation passes:
one forced repair and one escalation. An entity id containing "stubborn" fails on every
tier, so it lands in the human queue.
"""

from typing import Any

from kshitij.build.contract import Context, Contract, Target, Violation
from kshitij.kernel.models import StrictModel


class DummyCard(StrictModel):
    title: str
    summary: str


def title_present(card: dict[str, Any]) -> list[Violation]:
    if str(card.get("title", "")).strip():
        return []
    return [Violation("title_present", "title", "must not be empty")]


def summary_sentence(card: dict[str, Any]) -> list[Violation]:
    summary = str(card.get("summary", "")).strip()
    if len(summary) >= 20 and summary.endswith("."):
        return []
    return [
        Violation("summary_sentence", "summary", "must be one sentence of 20 or more characters")
    ]


async def context(target: Target) -> Context:
    return Context(
        variables={"entity_id": target.entity_id, "subject": target.subject},
        source_ref={
            "kind": "text",
            "title": "Dummy source (B18)",
            "text": f"The dummy contract builds a card for {target.entity_id}.",
        },
        inputs_ref=(f"dummy:{target.entity_id}",),
    )


DUMMY = Contract(
    name="dummy_card",
    task="build_dummy",
    version="v1",
    tier="fill",
    schema=DummyCard,
    entity_type="dummy",
    review_kind="build_dummy",
    context=context,
    rules=(title_present, summary_sentence),
    description="B18's dummy: one forced repair and one escalation on the fake model",
)
DUMMY_CONTRACTS = {DUMMY.name: DUMMY}
