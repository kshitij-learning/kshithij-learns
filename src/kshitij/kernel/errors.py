"""One error format for every endpoint: RFC 9457 problem+json with a stable code (§12)."""

import logging
from collections.abc import Mapping
from http import HTTPStatus
from math import ceil
from typing import Any, cast

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from opentelemetry import trace
from psycopg_pool import PoolTimeout
from starlette.background import BackgroundTask
from starlette.exceptions import HTTPException

from kshitij.kernel.models import StrictModel
from kshitij.resilience import RateLimited

log = logging.getLogger(__name__)


class Problem(StrictModel):
    type: str = "about:blank"
    title: str
    status: int
    code: str
    detail: str | None = None
    trace_id: str | None = None
    errors: list[dict[str, Any]] | None = None


class ApiError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        detail: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(detail or code)
        self.status = status
        self.code = code
        self.detail = detail
        self.headers = headers


def problem(
    status: int,
    code: str,
    detail: str | None = None,
    headers: Mapping[str, str] | None = None,
    errors: list[dict[str, Any]] | None = None,
) -> JSONResponse:
    context = trace.get_current_span().get_span_context()
    body = Problem(
        title=HTTPStatus(status).phrase,
        status=status,
        code=code,
        detail=detail,
        trace_id=format(context.trace_id, "032x") if context.is_valid else None,
        errors=errors,
    )
    return JSONResponse(
        body.model_dump(exclude_none=True),
        status_code=status,
        headers=headers,
        media_type="application/problem+json",
    )


# Starlette types every handler as (Request, Exception); each is registered for one class.
async def _api_error(_: Request, exc: Exception) -> JSONResponse:
    error = cast(ApiError, exc)
    return problem(error.status, error.code, error.detail, error.headers)


async def _http_error(_: Request, exc: Exception) -> JSONResponse:
    error = cast(HTTPException, exc)
    code = HTTPStatus(error.status_code).name.lower()
    return problem(error.status_code, code, None, error.headers)


async def _invalid_request(_: Request, exc: Exception) -> JSONResponse:
    # Field locations and messages only: echoing the submitted values could leak personal data.
    errors = [
        {"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]}
        for e in cast(RequestValidationError, exc).errors()
    ]
    return problem(422, "invalid_request", "The request does not match the schema.", None, errors)


async def _database(request: Request, exc: Exception) -> JSONResponse:
    """§7.1: a database that is full, slow or away sheds load; the client may try again."""
    log.error("database unavailable: %s", type(exc).__name__)
    response = problem(503, "database_busy", "Try again in a moment.", {"Retry-After": "2"})
    if not isinstance(exc, PoolTimeout | psycopg.errors.QueryCanceled):
        # A connection was lost, so its idle neighbours probably are too (a database restart).
        # Replace them now, rather than failing one request for each.
        response.background = BackgroundTask(request.app.state.pool.check)
    return response


async def _rate_limited(_: Request, exc: Exception) -> JSONResponse:
    wait = str(ceil(cast(RateLimited, exc).retry_after))
    return problem(429, "rate_limited", "Too many requests.", {"Retry-After": wait})


async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
    log.exception("unhandled error", exc_info=exc)
    return problem(500, "internal", "Unexpected error; quote the trace_id when reporting it.")


def install(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(HTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _invalid_request)
    app.add_exception_handler(RateLimited, _rate_limited)
    # A connection lost or refused, no free connection, a statement over its time limit.
    for lost in (psycopg.OperationalError, PoolTimeout):
        app.add_exception_handler(lost, _database)
    app.add_exception_handler(Exception, _unexpected)
