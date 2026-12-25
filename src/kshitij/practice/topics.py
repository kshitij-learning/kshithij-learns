"""Topics a student can practise (baseline §3 "practice by topic", §13; B42 decision 1).

GET /v1/topics lists every concept that has covered questions in a live chapter (B48),
directly or below it, with how many: subjects, chapters and topics, in tree order. Only
covered questions count, as practice and chapter tests serve only those (B30 decision 4).
"""

from collections import Counter
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import Field

from kshitij.kernel.auth import Principal, require_roles
from kshitij.kernel.db import runtime_transaction
from kshitij.kernel.models import StrictModel
from kshitij.practice.api import content, live, student_id

router = APIRouter(prefix="/v1", tags=["practice"])
Student = Annotated[Principal, Depends(require_roles("student"))]


class TopicOut(StrictModel):
    concept_id: str
    name: str
    level: int
    parent_id: str | None
    questions: int


class TopicsOut(StrictModel):
    content_versions: list[str] = Field(description="the live version of each chapter")
    topics: list[TopicOut]


def tree(nodes: dict[str, tuple[str, int, str | None]], own: Counter[str]) -> list[TopicOut]:
    """Counts rolled up to every ancestor; nodes without questions dropped; depth-first by
    name, so a chapter is followed by its topics."""
    total: Counter[str] = Counter()
    for concept, n in own.items():
        seen: set[str] = set()
        node: str | None = concept
        while node is not None and node in nodes and node not in seen:  # guards a bad cycle
            seen.add(node)
            total[node] += n
            node = nodes[node][2]
    children: dict[str | None, list[str]] = {}
    for concept in total:
        children.setdefault(nodes[concept][2], []).append(concept)
    out: list[TopicOut] = []

    def walk(parent: str | None) -> None:
        for concept in sorted(children.get(parent, []), key=lambda c: (nodes[c][0], c)):
            name, level, parent_id = nodes[concept]
            out.append(
                TopicOut(
                    concept_id=concept,
                    name=name,
                    level=level,
                    parent_id=parent_id,
                    questions=total[concept],
                )
            )
            walk(concept)

    roots = {c for c in total if nodes[c][2] not in total}
    for root in sorted(roots, key=lambda c: (nodes[c][0], c)):
        name, level, parent_id = nodes[root]
        out.append(
            TopicOut(
                concept_id=root, name=name, level=level, parent_id=parent_id, questions=total[root]
            )
        )
        walk(root)
    return out


@router.get("/topics", response_model=TopicsOut)
async def topics(request: Request, response: Response, principal: Student) -> TopicsOut:
    """Subjects, chapters and topics with covered questions in the live versions, with
    how many each holds (its own and everything below it)."""
    sid, versions = student_id(principal), await live(request)
    async with runtime_transaction(request.app.state.pool, sid) as conn:
        # By question id, so one that two versions hold counts once.
        served = {
            q.question_id: q.concept_id
            for version in reversed(versions)
            for q in await content(request).served(conn, version)
        }
        rows = await (
            await conn.execute("SELECT concept_id, name, level, parent_id FROM concept_nodes")
        ).fetchall()
    nodes = {
        str(r[0]): (str(r[1]), int(str(r[2])), None if r[3] is None else str(r[3])) for r in rows
    }
    response.headers["X-Content-Version"] = ", ".join(versions)
    return TopicsOut(
        content_versions=list(versions),
        topics=tree(nodes, Counter(served.values())),
    )
