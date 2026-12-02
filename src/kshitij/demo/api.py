"""Demo seed and reset over HTTP (baseline §12; B45 decision 3). Mounted only in dev and
staging, admin only. Reset removes the demo students' own rows and seeds again."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request

from kshitij.demo import seed
from kshitij.kernel.auth import Principal, require_roles
from kshitij.kernel.models import StrictModel
from kshitij.practice.api import content, pinned

router = APIRouter(prefix="/v1/demo", tags=["demo"])
Admin = Annotated[Principal, Depends(require_roles("admin"))]


class AccountOut(StrictModel):
    auth_uid: str
    roles: list[str]
    student: bool
    seeded: dict[str, int]


class SeedOut(StrictModel):
    content_version: str
    accounts: list[AccountOut]


class ResetOut(SeedOut):
    removed: dict[str, int]


@router.post("/seed", response_model=SeedOut)
async def demo_seed(request: Request, _: Admin) -> SeedOut:
    """Create whatever is missing of the demo accounts and Asha's history. Running it again
    changes nothing."""
    version = pinned(request)
    accounts: list[dict[str, Any]] = await seed.seed(
        request.app.state.pool, content(request), version
    )
    return SeedOut(content_version=version, accounts=[AccountOut(**a) for a in accounts])


@router.post("/reset", response_model=ResetOut)
async def demo_reset(request: Request, _: Admin) -> ResetOut:
    """Back to the start state: the demo students' answers, probes, tests, gaps and tutor
    conversations are removed, then seeded again. No other student's rows can be touched."""
    version = pinned(request)
    result = await seed.reset(request.app.state.pool, content(request), version)
    return ResetOut(
        content_version=version,
        accounts=[AccountOut(**a) for a in result["accounts"]],
        removed=result["removed"],
    )
