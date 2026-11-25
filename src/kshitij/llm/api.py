"""The LLM gateway over HTTP (baseline §12): POST /v1/llm/generate, POST /v1/llm/batches and
GET /v1/llm/batches/{id}. Studio-internal; ops and admin only until services call it with
their own identities."""

from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from pydantic import Field

from kshitij.kernel.auth import Principal, require_roles
from kshitij.kernel.errors import ApiError
from kshitij.kernel.models import StrictModel
from kshitij.llm.batch import MAX_ITEMS, Batches, BatchItem, BatchView
from kshitij.llm.gateway import Call, Gateway
from kshitij.llm.routing import Tier
from kshitij.llm.types import (
    BatchInvalid,
    BatchNotFound,
    BudgetExceeded,
    CacheTooSmall,
    CacheUnavailable,
    CachingUnsupported,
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
    if isinstance(exc, BatchInvalid):
        return ApiError(422, "invalid_batch", str(exc))
    if isinstance(exc, BatchNotFound):
        return ApiError(404, "not_found", str(exc))
    if isinstance(exc, CachingUnsupported):
        return ApiError(422, "caching_unsupported", str(exc))
    if isinstance(exc, CacheTooSmall):
        return ApiError(422, "cache_too_small", str(exc))
    if isinstance(exc, CacheUnavailable):
        return ApiError(409, "cache_unavailable", str(exc))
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


class BatchItemIn(StrictModel):
    key: str = Field(min_length=1, max_length=200)
    variables: dict[str, str] = Field(default_factory=dict)
    entity_type: str | None = None
    entity_id: str | None = None


class BatchRequest(StrictModel):
    task: str
    prompt_version: str
    tier: Tier
    items: list[BatchItemIn] = Field(min_length=1, max_length=MAX_ITEMS)
    response_schema: dict[str, Any] | None = None
    run_id: str | None = None
    run_cap_usd: Decimal | None = Field(default=None, gt=0)


class BatchItemOut(StrictModel):
    key: str
    status: str
    text: str | None
    data: Any
    error: str | None
    cost_usd: Decimal


class BatchResponse(StrictModel):
    batch_id: UUID
    parent_batch_id: UUID | None
    child_batch_id: UUID | None
    state: str
    collected: bool
    task: str
    prompt_version: str
    tier: str
    model: str
    location: str
    reserved_usd: Decimal
    cost_usd: Decimal
    counts: dict[str, int]
    items: list[BatchItemOut]


def _batch_out(view: BatchView) -> BatchResponse:
    return BatchResponse(
        **{k: v for k, v in view.__dict__.items() if k != "items"},
        items=[BatchItemOut(**item.__dict__) for item in view.items],
    )


@router.post("/batches", response_model=BatchResponse, status_code=status.HTTP_202_ACCEPTED)
async def submit_batch(
    body: BatchRequest,
    request: Request,
    _: Annotated[Principal, Depends(require_roles("ops", "admin"))],
) -> BatchResponse:
    """Send a Batch API job (half the live price, results within about 24 h)."""
    batches: Batches = request.app.state.batches
    items = [BatchItem(i.key, i.variables, i.entity_type, i.entity_id) for i in body.items]
    try:
        view = await batches.submit(
            body.task,
            body.prompt_version,
            body.tier,
            items,
            body.response_schema,
            body.run_id,
            body.run_cap_usd,
        )
    except (LlmError, CircuitOpen) as exc:
        raise to_api_error(exc) from exc
    return _batch_out(view)


@router.get("/batches/{batch_id}", response_model=BatchResponse)
async def get_batch(
    batch_id: UUID,
    request: Request,
    _: Annotated[Principal, Depends(require_roles("ops", "admin"))],
) -> BatchResponse:
    """Poll the job once and, the first time it is finished, collect and cost its results."""
    batches: Batches = request.app.state.batches
    try:
        view = await batches.refresh(batch_id)
    except (LlmError, CircuitOpen) as exc:
        raise to_api_error(exc) from exc
    return _batch_out(view)
