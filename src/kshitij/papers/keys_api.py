"""Answer-key routes (B13): ops and admin upload a key; faculty, ops and admin read its report.

`POST /v1/papers/{id}/answer-key` takes `{source, entries: [{nta_question_id, answer}]}`
and stores it as the paper's next version (201), joins it to the approved questions and
returns the report. The same entries again are refused (409 `same_key`). `GET` returns the
current version's report (404 `no_key` when there is none).

`POST /v1/answer-keys/import` reads NTA's published key PDF from the papers bucket
(`papers/nta_key.py`) and stores each valid paper's part of it the same way.
`POST /v1/answer-keys?filename=` takes the key PDF itself as the body (B46, the Studio).
"""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field

from kshitij.kernel.auth import Principal, require_roles
from kshitij.kernel.errors import ApiError
from kshitij.kernel.models import StrictModel
from kshitij.papers.api import read_pdf_body
from kshitij.papers.intake import PaperNotFound
from kshitij.papers.keys import AnswerKeyError, AnswerKeys, KeyReport
from kshitij.papers.nta_key import KeyImport, import_key, store_and_import_key

router = APIRouter(prefix="/v1/papers", tags=["papers"])
import_router = APIRouter(prefix="/v1/answer-keys", tags=["papers"])
Ops = Annotated[Principal, Depends(require_roles("ops", "admin"))]
Reader = Annotated[Principal, Depends(require_roles("faculty", "ops", "admin"))]


class KeyEntryIn(StrictModel):
    nta_question_id: str = Field(min_length=1, max_length=40)
    answer: str = Field(max_length=200)


class AnswerKeyIn(StrictModel):
    source: str = Field(min_length=1, max_length=500)
    entries: list[KeyEntryIn] = Field(max_length=300)


class InvalidEntryOut(StrictModel):
    nta_question_id: str
    answer: str
    reason: str


class ChangedOut(StrictModel):
    number: int
    before: str | None
    after: str | None


class KeyReportOut(StrictModel):
    paper_id: str
    version: int
    source: str
    matched: list[int]
    missing: list[int]
    foreign: list[str]
    invalid: list[InvalidEntryOut]
    dropped: list[int]
    changed: list[ChangedOut]
    joined: int
    awaiting: list[int]


def _out(r: KeyReport) -> KeyReportOut:
    return KeyReportOut.model_validate(r.__dict__)


def _keys(request: Request) -> AnswerKeys:
    return request.app.state.answer_keys  # type: ignore[no-any-return]


def _error(paper_id: str, exc: Exception) -> ApiError:
    if isinstance(exc, PaperNotFound):
        return ApiError(404, "not_found", f"no paper {paper_id!r}")
    assert isinstance(exc, AnswerKeyError)  # noqa: S101 - the only other caught type
    return ApiError(exc.status, exc.code, str(exc))


@router.post("/{paper_id}/answer-key", response_model=KeyReportOut, status_code=201)
async def upload_key(
    paper_id: str, body: AnswerKeyIn, request: Request, principal: Ops
) -> KeyReportOut:
    try:
        found = await _keys(request).upload(
            paper_id,
            body.source,
            [e.model_dump() for e in body.entries],
            principal.user_id,
        )
    except (PaperNotFound, AnswerKeyError) as exc:
        raise _error(paper_id, exc) from exc
    return _out(found)


@router.get("/{paper_id}/answer-key", response_model=KeyReportOut)
async def current_key(paper_id: str, request: Request, _: Reader) -> KeyReportOut:
    try:
        found = await _keys(request).current(paper_id)
    except (PaperNotFound, AnswerKeyError) as exc:
        raise _error(paper_id, exc) from exc
    if found is None:
        raise ApiError(404, "no_key", f"paper {paper_id} has no answer key")
    return _out(found)


class KeyImportIn(StrictModel):
    uri: str = Field(min_length=6, max_length=1024, pattern=r"^(gs|file)://")


class KeyLineOut(StrictModel):
    nta_question_id: str
    answer: str
    printed: str


class PaperKeyOut(StrictModel):
    paper_id: str
    status: str
    report: KeyReportOut


class KeyImportOut(StrictModel):
    source: str
    lines: int
    papers: list[PaperKeyOut]
    unmatched: int
    unusual: list[KeyLineOut]


def _import_out(found: KeyImport) -> KeyImportOut:
    return KeyImportOut(
        source=found.source,
        lines=found.lines,
        papers=[
            PaperKeyOut(paper_id=p.paper_id, status=p.status, report=_out(p.report))
            for p in found.papers
        ],
        unmatched=found.unmatched,
        unusual=[KeyLineOut.model_validate(x.__dict__) for x in found.unusual],
    )


@import_router.post(
    "",
    response_model=KeyImportOut,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}},
        }
    },
)
async def upload_nta_key(
    request: Request,
    principal: Ops,
    filename: Annotated[str, Query(min_length=1, max_length=255, pattern=r"^[^/\\]+$")],
) -> KeyImportOut:
    """NTA's key PDF sent as the body (B46, the Studio's Papers tab): stored in the papers
    bucket, then imported as `/import` does. 413 over 25 MB, 415 not a PDF, 422 `not_a_key`."""
    data = await read_pdf_body(request)
    try:
        found = await store_and_import_key(_keys(request), data, filename, principal.user_id)
    except AnswerKeyError as exc:
        raise ApiError(exc.status, exc.code, str(exc)) from exc
    return _import_out(found)


@import_router.post("/import", response_model=KeyImportOut)
async def import_nta_key(body: KeyImportIn, request: Request, principal: Ops) -> KeyImportOut:
    """NTA's key PDF, already copied into the papers bucket: each valid paper it covers gets
    its part as a new key version (or `already_stored`); the rest of the key is counted as
    `unmatched`, and answers worth a look are listed as `unusual`."""
    try:
        found = await import_key(_keys(request), body.uri, principal.user_id)
    except AnswerKeyError as exc:
        raise ApiError(exc.status, exc.code, str(exc)) from exc
    return _import_out(found)
