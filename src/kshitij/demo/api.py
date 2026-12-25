"""Demo seed and reset over HTTP (baseline §12; B45 decision 3). Mounted only in dev and
staging, admin only. Reset removes the demo students' own rows and seeds again; both stage
the Studio's demo drafts that are not pending (B41). The alert drill (B51) is here because
it too must never exist in prod."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request

from kshitij.demo import drill, review, seed
from kshitij.kernel.auth import Principal, require_roles
from kshitij.kernel.models import StrictModel
from kshitij.practice.api import content, live_chapters

router = APIRouter(prefix="/v1/demo", tags=["demo"])
Admin = Annotated[Principal, Depends(require_roles("admin"))]


CHAPTER = "MAT.CONICS"  # Asha's story and the staged drafts are on this chapter


async def demo_version(request: Request) -> str:
    """The demo chapter's live version, else (tests and local runs) the first one live."""
    found = await live_chapters(request)
    return found.by_chapter.get(CHAPTER, found.versions[0])


class AccountOut(StrictModel):
    auth_uid: str
    roles: list[str]
    student: bool
    seeded: dict[str, int]


class SeedOut(StrictModel):
    content_version: str
    accounts: list[AccountOut]
    review_items_staged: int


class ResetOut(SeedOut):
    removed: dict[str, int]


@router.post("/seed", response_model=SeedOut)
async def demo_seed(request: Request, _: Admin) -> SeedOut:
    """Create whatever is missing of the demo accounts, Asha's history and the Studio's staged
    items. Running it again changes nothing."""
    version = await demo_version(request)
    accounts: list[dict[str, Any]] = await seed.seed(
        request.app.state.pool, content(request), version
    )
    return SeedOut(
        content_version=version,
        accounts=[AccountOut(**a) for a in accounts],
        review_items_staged=await review.stage(request.app.state.review, version),
    )


@router.post("/reset", response_model=ResetOut)
async def demo_reset(request: Request, _: Admin) -> ResetOut:
    """Back to the start state: the demo students' answers, probes, tests, gaps and tutor
    conversations are removed, then seeded again, and every decided Studio draft is staged
    again (decisions stay in the audit trail). No other student's rows can be touched."""
    version = await demo_version(request)
    result = await seed.reset(request.app.state.pool, content(request), version)
    return ResetOut(
        content_version=version,
        accounts=[AccountOut(**a) for a in result["accounts"]],
        removed=result["removed"],
        review_items_staged=await review.stage(request.app.state.review, version),
    )


class DrillOut(StrictModel):
    alert: drill.Alert
    events: int


@router.post("/alert-drill/{alert}", response_model=DrillOut)
async def alert_drill(alert: drill.Alert, _: Admin) -> DrillOut:
    """Log what a real breach would log, so the alert, its email and its runbook can be tried
    (docs/RUNBOOKS.md). `availability` answers 500 instead: that alert counts real failures."""
    return DrillOut(alert=alert, events=drill.breach(alert))
