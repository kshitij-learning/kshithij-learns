"""Paper intake over HTTP (baseline §12 `papers`; B11).

POST /v1/papers takes the PDF itself as the request body (`Content-Type: application/pdf`,
at most 25 MB) and the file's name as `?filename=`. Ops and admin upload, parse and validate
(B11 decision 5); faculty, ops and admin read. Upload honours Idempotency-Key; parse and
validate are idempotent by nature, since each replaces what the previous run wrote.
"""

import hashlib
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request

from kshitij.kernel.auth import Principal, require_roles
from kshitij.kernel.errors import ApiError
from kshitij.kernel.models import StrictModel
from kshitij.papers.intake import Duplicate, Intake, NotParsed, Paper, PaperLayout, PaperNotFound
from kshitij.papers.layout import SUBJECTS, LayoutError
from kshitij.resilience import IdempotencyConflict
from kshitij.resilience.idempotency import Idempotency, fingerprint

router = APIRouter(prefix="/v1/papers", tags=["papers"])
Ops = Annotated[Principal, Depends(require_roles("ops", "admin"))]
Reader = Annotated[Principal, Depends(require_roles("faculty", "ops", "admin"))]
MAX_BYTES = 25 * 1024 * 1024  # Cloud Run refuses HTTP/1 requests over 32 MB
PaperState = Literal["uploaded", "parsed", "valid", "invalid"]


class PaperIssueOut(StrictModel):
    code: str
    message: str


class SubjectCountOut(StrictModel):
    subject: str
    mcq: int
    numeric: int


class PaperOut(StrictModel):
    paper_id: str
    exam_type: str
    year: int
    session: str
    question_paper_name: str
    filename: str
    size_bytes: int
    sha256: str
    pages: int
    state: PaperState
    issues: list[PaperIssueOut]
    questions: int
    by_subject: list[SubjectCountOut]
    uploaded_by: str
    ingested_at: datetime
    parsed_at: datetime | None
    validated_at: datetime | None


class LayoutQuestionOut(StrictModel):
    position: int
    number: int
    source_question_id: str
    question_type: Literal["MCQ", "SA"]
    subject: str | None
    section: str | None
    page: int
    option_ids: list[str]


class PaperLayoutOut(StrictModel):
    paper: PaperOut
    layout: list[LayoutQuestionOut]


class PapersOut(StrictModel):
    papers: list[PaperOut]
    next_cursor: str | None


def _intake(request: Request) -> Intake:
    return request.app.state.intake  # type: ignore[no-any-return]


def _paper(paper: Paper, counts: dict[tuple[str | None, str], int]) -> PaperOut:
    subjects = [*SUBJECTS, *sorted({s for s, _ in counts if s and s not in SUBJECTS})]
    return PaperOut(
        paper_id=paper.paper_id,
        exam_type=paper.exam_type,
        year=paper.year,
        session=paper.session,
        question_paper_name=paper.question_paper_name,
        filename=paper.filename,
        size_bytes=paper.size_bytes,
        sha256=paper.sha256,
        pages=paper.pages,
        state=paper.state,  # type: ignore[arg-type]  # the table's CHECK holds the list
        issues=[PaperIssueOut(code=i.code, message=i.message) for i in paper.issues],
        questions=sum(counts.values()),
        by_subject=[
            SubjectCountOut(
                subject=s, mcq=counts.get((s, "MCQ"), 0), numeric=counts.get((s, "SA"), 0)
            )
            for s in subjects
            if counts.get((s, "MCQ")) or counts.get((s, "SA"))
        ],
        uploaded_by=paper.uploaded_by,
        ingested_at=paper.ingested_at,
        parsed_at=paper.parsed_at,
        validated_at=paper.validated_at,
    )


def _layout(found: PaperLayout) -> PaperLayoutOut:
    counts: dict[tuple[str | None, str], int] = {}
    for q in found.questions:
        counts[(q.subject, q.question_type)] = counts.get((q.subject, q.question_type), 0) + 1
    return PaperLayoutOut(
        paper=_paper(found.paper, counts),
        layout=[LayoutQuestionOut(**q.__dict__) for q in found.questions],
    )


def _not_found(paper_id: str) -> ApiError:
    return ApiError(404, "not_found", f"no paper {paper_id!r}")


async def _body(request: Request) -> bytes:
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/pdf":
        raise ApiError(415, "unsupported_media_type", "send the PDF as application/pdf")
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BYTES:
        raise ApiError(413, "too_large", f"a paper may be at most {MAX_BYTES // 2**20} MB")
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BYTES:
            raise ApiError(413, "too_large", f"a paper may be at most {MAX_BYTES // 2**20} MB")
        chunks.append(chunk)
    pdf = b"".join(chunks)
    if not pdf:
        raise ApiError(422, "empty_upload", "the request body is empty")
    return pdf


@router.post(
    "",
    response_model=PaperOut,
    status_code=201,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}},
        }
    },
)
async def upload(
    request: Request,
    principal: Ops,
    filename: Annotated[str, Query(min_length=1, max_length=255, pattern=r"^[^/\\]+$")],
    idempotency_key: Annotated[str | None, Header(max_length=200)] = None,
) -> PaperOut:
    """Upload an NTA question paper. Refuses a file already uploaded (409 `duplicate_file`),
    a shift already uploaded as another file (409 `duplicate_session`), and a PDF whose page 1
    does not name a JEE Main paper 1 date and shift (422 `unsupported_layout`)."""
    pdf = await _body(request)
    intake = _intake(request)

    async def go() -> str:
        return _paper(await intake.upload(pdf, filename, principal.user_id), {}).model_dump_json()

    try:
        if idempotency_key is None:
            return PaperOut.model_validate_json(await go())
        idempotency: Idempotency = request.app.state.idempotency
        stored = await idempotency.run(
            f"{principal.user_id}:POST /v1/papers:{idempotency_key}",
            fingerprint({"sha256": hashlib.sha256(pdf).hexdigest(), "filename": filename}),
            go,
        )
        return PaperOut.model_validate_json(stored)
    except IdempotencyConflict as exc:
        raise ApiError(409, "idempotency_conflict", str(exc)) from exc
    except Duplicate as exc:
        raise ApiError(409, exc.code, exc.message) from exc
    except LayoutError as exc:
        raise ApiError(415 if exc.code == "not_pdf" else 422, exc.code, exc.message) from exc


@router.get("", response_model=PapersOut)
async def papers(
    request: Request,
    _: Reader,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
) -> PapersOut:
    intake = _intake(request)
    found, next_cursor = await intake.papers(limit, cursor)
    counts = await intake.counts([p.paper_id for p in found])
    return PapersOut(papers=[_paper(p, counts[p.paper_id]) for p in found], next_cursor=next_cursor)


@router.get("/{paper_id}", response_model=PaperLayoutOut)
async def paper(paper_id: str, request: Request, _: Reader) -> PaperLayoutOut:
    """The paper and its layout: every question's number, NTA ids, type, subject and page."""
    try:
        return _layout(await _intake(request).layout(paper_id))
    except PaperNotFound as exc:
        raise _not_found(paper_id) from exc


@router.post("/{paper_id}/parse", response_model=PaperLayoutOut)
async def parse(paper_id: str, request: Request, _: Ops) -> PaperLayoutOut:
    """Read the stored PDF's text layer and replace the paper's layout. No model is called."""
    try:
        return _layout(await _intake(request).parse(paper_id))
    except PaperNotFound as exc:
        raise _not_found(paper_id) from exc
    except LayoutError as exc:
        raise ApiError(422, exc.code, exc.message) from exc


@router.post("/{paper_id}/validate", response_model=PaperLayoutOut)
async def validate(paper_id: str, request: Request, _: Ops) -> PaperLayoutOut:
    """Check the layout: 75 questions, 20 MCQ + 5 numeric per subject, four option ids per
    MCQ, numbers 1 to 75 in order, no repeated id. Marks the paper `valid` or `invalid`."""
    try:
        return _layout(await _intake(request).validate(paper_id))
    except PaperNotFound as exc:
        raise _not_found(paper_id) from exc
    except NotParsed as exc:
        raise ApiError(409, "not_parsed", str(exc)) from exc
