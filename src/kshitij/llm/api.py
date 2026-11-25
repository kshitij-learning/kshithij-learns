"""POST /v1/llm/generate (baseline §12): studio-internal; ops and admin only until services
call it with their own identities."""

from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from kshitij.kernel.auth import Principal, require_roles
from kshitij.kernel.errors import ApiError
from kshitij.kernel.models import StrictModel
from kshitij.llm.gateway import Call, Gateway
from kshitij.llm.routing import Tier
from kshitij.llm.types import (
    BudgetExceeded,
    LlmError,
    ModelBlocked,
    OutputTruncated,
    PriceMissing,
    PromptError,
    ProviderError,
    SchemaInvalid,
)
from kshitij.resilience import BulkheadFull, CircuitOpen, TimedOut


class GenerateRequest(StrictModel):
    task: str
    prompt_version: str
    tier: Tier
    variables: dict[str, str] = Field(default_factory=dict)
    response_schema: dict[str, Any] | None = None
    run_id: str | None = None
    run_cap_usd: Decimal | None = Field(default=None, gt=0)
    entity_type: str | None = None
    entity_id: str | None = None


class GenerateResponse(StrictModel):
    call_id: UUID
    model: str
    location: str
    text: str
    data: Any
    cost_usd: Decimal
    cached: bool
    attempts: int


def to_api_error(exc: Exception) -> ApiError:
    """One HTTP meaning per gateway failure, each with a stable code (§12)."""
    if isinstance(exc, BudgetExceeded):
        return ApiError(402, "budget_exceeded", str(exc))
    if isinstance(exc, PromptError):
        return ApiError(422, "invalid_prompt", str(exc))
    if isinstance(exc, ModelBlocked):
        return ApiError(422, "model_blocked", str(exc))
    if isinstance(exc, (OutputTruncated, SchemaInvalid)):
        code = "output_truncated" if isinstance(exc, OutputTruncated) else "schema_invalid"
        return ApiError(502, code, str(exc))
    if isinstance(exc, CircuitOpen):
        retry_after = {"Retry-After": str(max(1, round(exc.retry_after)))}
        return ApiError(503, "model_unavailable", str(exc), retry_after)
    if isinstance(exc, BulkheadFull):
        return ApiError(503, "model_busy", str(exc), {"Retry-After": "1"})
    if isinstance(exc, TimedOut):
        return ApiError(504, "model_timeout", str(exc))
    if isinstance(exc, ProviderError):
        return ApiError(502, "model_error", str(exc))
    if isinstance(exc, PriceMissing):
        return ApiError(500, "unpriced_model", str(exc))
    raise exc


router = APIRouter(prefix="/v1/llm", tags=["llm"])


@router.post("/generate", response_model=GenerateResponse)
async def generate(
    body: GenerateRequest,
    request: Request,
    _: Annotated[Principal, Depends(require_roles("ops", "admin"))],
) -> GenerateResponse:
    gateway: Gateway = request.app.state.gateway
    call = Call(
        task=body.task,
        version=body.prompt_version,
        tier=body.tier,
        variables=body.variables,
        schema=body.response_schema,
        run_id=body.run_id,
        run_cap_usd=body.run_cap_usd,
        entity_type=body.entity_type,
        entity_id=body.entity_id,
    )
    try:
        result = await gateway.generate(call)
    except (LlmError, CircuitOpen, BulkheadFull, TimedOut) as exc:
        raise to_api_error(exc) from exc
    return GenerateResponse(
        call_id=result.call_id,
        model=result.model,
        location=result.location,
        text=result.text,
        data=result.data,
        cost_usd=result.cost_usd,
        cached=result.cached,
        attempts=result.attempts,
    )
