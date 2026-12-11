"""Vertex AI through the google-genai SDK (D12). The only module that imports the SDK.

Batch jobs (B04b) read their requests from, and write their results to, the batch bucket:
gs://<bucket>/batches/<batch_id>/input.jsonl and .../output/. Each request carries a label
with our item id; Vertex echoes the request in its output, which is how results are matched
(with the prompt text as a fallback), never by line order.
"""

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

import httpx2
from google import genai
from google.genai import errors, types

from kshitij.llm.types import (
    BatchResults,
    BatchState,
    CacheHandle,
    ConverseRequest,
    ConverseResponse,
    EmbedRequest,
    EmbedResponse,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    ToolCall,
    Turn,
)

RETRYABLE_STATUS = frozenset({408, 429})
LABEL = "kshitij_item"
JOB_STATES: dict[str, BatchState] = {
    "JOB_STATE_UNSPECIFIED": "queued",
    "JOB_STATE_QUEUED": "queued",
    "JOB_STATE_PENDING": "queued",
    "JOB_STATE_RUNNING": "running",
    "JOB_STATE_UPDATING": "running",
    "JOB_STATE_CANCELLING": "running",
    "JOB_STATE_PAUSED": "running",  # resumable, so not finished
    "JOB_STATE_SUCCEEDED": "succeeded",
    "JOB_STATE_PARTIALLY_SUCCEEDED": "partially_succeeded",
    "JOB_STATE_FAILED": "failed",
    "JOB_STATE_CANCELLED": "cancelled",
    "JOB_STATE_EXPIRED": "expired",
}


def classify(code: int | None) -> bool:
    """Whether an HTTP status is worth retrying: throttling, timeouts and server errors."""
    return code is None or code in RETRYABLE_STATUS or code >= 500


async def _vertex[T](call: Callable[[], Awaitable[T]]) -> T:
    try:
        return await call()
    except errors.APIError as exc:
        raise ProviderError(
            exc.code, classify(exc.code), f"vertex {exc.code}: {exc.message}"
        ) from exc
    except httpx2.TransportError as exc:  # google-genai 3.x sends requests with httpx2
        raise ProviderError(None, True, f"vertex unreachable: {exc}") from exc


class VertexProvider:
    def __init__(self, project: str, batch_bucket: str | None = None) -> None:
        self.project = project
        self.batch_bucket = batch_bucket
        self._clients: dict[str, genai.Client] = {}
        self._storage_client: Any = None

    def _client(self, location: str) -> genai.Client:
        if location not in self._clients:
            self._clients[location] = genai.Client(
                vertexai=True, project=self.project, location=location
            )
        return self._clients[location]

    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        config = types.GenerateContentConfig(
            max_output_tokens=request.max_output_tokens,
            thinking_config=types.ThinkingConfig(thinking_level=request.thinking_level.upper())  # type: ignore[arg-type]
            if request.thinking_level
            else None,
            response_mime_type="application/json" if request.response_schema else None,
            response_json_schema=request.response_schema,
            cached_content=request.cached_content,
            tools=[builtin_tool(t) for t in request.builtin_tools] or None,
        )
        response = await _vertex(
            lambda: self._client(request.location).aio.models.generate_content(
                model=request.model, contents=generate_contents(request), config=config
            )
        )
        return to_response(response)

    async def converse(self, request: ConverseRequest) -> ConverseResponse:
        """A multi-turn call with function declarations (B32). Tools are only declared: the
        SDK's automatic function calling stays off, so every call returns to the gateway."""
        config = types.GenerateContentConfig(
            system_instruction=request.system,
            max_output_tokens=request.max_output_tokens,
            thinking_config=types.ThinkingConfig(thinking_level=request.thinking_level.upper())  # type: ignore[arg-type]
            if request.thinking_level
            else None,
            tools=[
                types.Tool(
                    function_declarations=[
                        types.FunctionDeclaration(
                            name=t.name,
                            description=t.description,
                            parameters_json_schema=t.parameters,
                        )
                        for t in request.tools
                    ]
                )
            ]
            if request.tools
            else None,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        response = await _vertex(
            lambda: self._client(request.location).aio.models.generate_content(
                model=request.model, contents=contents(request.turns), config=config
            )
        )
        base = to_response(response)
        candidate = response.candidates[0] if response.candidates else None
        parts = (candidate.content.parts or []) if candidate and candidate.content else []
        calls = tuple(
            ToolCall(
                name=p.function_call.name or "",
                args=dict(p.function_call.args or {}),
                call_id=p.function_call.id,
                signature=p.thought_signature,
            )
            for p in parts
            if p.function_call is not None
        )
        return ConverseResponse(**base.__dict__, calls=calls)

    async def count_tokens(self, model: str, location: str, text: str) -> int:
        counted = await _vertex(
            lambda: self._client(location).aio.models.count_tokens(model=model, contents=text)
        )
        return counted.total_tokens or 0

    async def embed(self, request: EmbedRequest) -> EmbedResponse:
        """One text per request (gemini-embedding-001 on Vertex). Over-long text is refused,
        not silently cut (B05 decision 5)."""
        config = types.EmbedContentConfig(
            task_type=request.task_type,
            output_dimensionality=request.dimensions,
            title=request.title,
            auto_truncate=False,
        )
        response = await _vertex(
            lambda: self._client(request.location).aio.models.embed_content(
                model=request.model, contents=request.text, config=config
            )
        )
        embedding = response.embeddings[0] if response.embeddings else None
        if embedding is None or not embedding.values:
            raise ProviderError(None, False, "vertex returned no embedding")
        stats = embedding.statistics
        tokens = int(stats.token_count or 0) if stats is not None else 0
        return EmbedResponse(list(embedding.values), tokens)

    # --- explicit context caches -------------------------------------------------------

    async def create_cache(
        self, model: str, location: str, text: str, ttl_seconds: int
    ) -> CacheHandle:
        config = types.CreateCachedContentConfig(
            contents=[types.Content(role="user", parts=[types.Part(text=text)])],
            ttl=f"{ttl_seconds}s",
        )
        cache = await _vertex(
            lambda: self._client(location).aio.caches.create(model=model, config=config)
        )
        usage = cache.usage_metadata
        if cache.name is None or cache.expire_time is None or usage is None:
            raise ProviderError(None, False, "vertex returned an incomplete context cache")
        return CacheHandle(cache.name, usage.total_token_count or 0, cache.expire_time)

    async def update_cache(self, location: str, name: str, ttl_seconds: int) -> datetime:
        config = types.UpdateCachedContentConfig(ttl=f"{ttl_seconds}s")
        cache = await _vertex(
            lambda: self._client(location).aio.caches.update(name=name, config=config)
        )
        if cache.expire_time is None:
            raise ProviderError(None, False, "vertex returned a cache without an expiry")
        return cache.expire_time

    async def delete_cache(self, location: str, name: str) -> None:
        await _vertex(lambda: self._client(location).aio.caches.delete(name=name))

    # --- Batch API -------------------------------------------------------------------------

    async def submit_batch(
        self, batch_id: str, model: str, location: str, requests: dict[str, ProviderRequest]
    ) -> str:
        bucket = self._bucket()
        prefix = f"batches/{batch_id}"
        lines = "\n".join(
            json.dumps(batch_line(label, request)) for label, request in requests.items()
        )
        await asyncio.to_thread(self._upload, f"{prefix}/input.jsonl", lines)
        config = types.CreateBatchJobConfig(
            display_name=f"kshitij-{batch_id}", dest=f"gs://{bucket}/{prefix}/output"
        )
        job = await _vertex(
            lambda: self._client(location).aio.batches.create(
                model=model, src=f"gs://{bucket}/{prefix}/input.jsonl", config=config
            )
        )
        if job.name is None:
            raise ProviderError(None, False, "vertex returned a batch job without a name")
        return job.name

    async def batch_state(self, location: str, job: str) -> BatchState:
        found = await _vertex(lambda: self._client(location).aio.batches.get(name=job))
        return JOB_STATES[found.state.name if found.state else "JOB_STATE_UNSPECIFIED"]

    async def batch_results(
        self, location: str, job: str, requests: dict[str, ProviderRequest]
    ) -> BatchResults:
        found = await _vertex(lambda: self._client(location).aio.batches.get(name=job))
        uri = found.dest.gcs_uri if found.dest else None
        if not uri:
            raise ProviderError(None, False, f"batch job {job} reports no output location")
        prefix = uri.removeprefix(f"gs://{self._bucket()}/")
        files = await asyncio.to_thread(self._read_outputs, prefix)
        by_text = {request.prompt: label for label, request in requests.items()}
        results: BatchResults = {}
        for body in files:
            for line in body.splitlines():
                if line.strip():
                    label, outcome = parse_line(json.loads(line), by_text)
                    if label is not None:
                        results[label] = outcome
        return results

    def _bucket(self) -> str:
        if not self.batch_bucket:
            raise ProviderError(
                None, False, "no batch bucket configured (KSHITIJ_LLM_BATCH_BUCKET)"
            )
        return self.batch_bucket

    def _storage(self) -> Any:
        if self._storage_client is None:
            from google.cloud import storage  # type: ignore[attr-defined,import-untyped,unused-ignore]  # batch only

            self._storage_client = storage.Client(project=self.project)
        return self._storage_client

    def _upload(self, path: str, data: str) -> None:
        blob = self._storage().bucket(self._bucket()).blob(path)
        blob.upload_from_string(data, content_type="application/jsonl")

    def _read_outputs(self, prefix: str) -> list[str]:
        blobs = self._storage().list_blobs(self._bucket(), prefix=prefix)
        return [blob.download_as_text() for blob in blobs if blob.name.endswith(".jsonl")]


def generate_contents(request: ProviderRequest) -> Any:
    """The prompt alone, or the documents (B12) followed by the prompt, as one user turn."""
    if not request.documents:
        return request.prompt
    parts = [types.Part.from_bytes(data=d.data, mime_type=d.mime_type) for d in request.documents]
    return [types.Content(role="user", parts=[*parts, types.Part.from_text(text=request.prompt)])]


def batch_line(label: str, request: ProviderRequest) -> dict[str, Any]:
    """One input line in the Vertex batch format (REST field names)."""
    if request.documents:
        raise ValueError("batch requests carry text only; documents go live (B12)")
    config: dict[str, Any] = {"maxOutputTokens": request.max_output_tokens}
    if request.thinking_level:
        config["thinkingConfig"] = {"thinkingLevel": request.thinking_level.upper()}
    if request.response_schema is not None:
        config["responseMimeType"] = "application/json"
        config["responseJsonSchema"] = request.response_schema
    return {
        "request": {
            "contents": [{"role": "user", "parts": [{"text": request.prompt}]}],
            "generationConfig": config,
            "labels": {LABEL: label},
        }
    }


def parse_line(
    line: dict[str, Any], by_text: dict[str, str]
) -> tuple[str | None, ProviderResponse | ProviderError]:
    """(our label, the outcome) for one output line; a failed line carries `status`."""
    request = line.get("request") or {}
    label = (request.get("labels") or {}).get(LABEL)
    if label is None:
        parts = [p.get("text", "") for c in request.get("contents", []) for p in c.get("parts", [])]
        label = by_text.get("".join(parts))
    status = line.get("status") or ""
    if status:
        match = re.search(r'"code"\s*:\s*(\d{3})', status)
        code = int(match.group(1)) if match else None
        return label, ProviderError(code, classify(code), f"vertex batch: {status[:500]}")
    response = types.GenerateContentResponse.model_validate(line.get("response") or {})
    return label, to_response(response)


def contents(turns: tuple[Turn, ...]) -> list[types.Content]:
    """Our turns as Gemini content. The results of calls the model made together go back
    together, in one content with one function response per call (Gemini refuses them
    split across contents)."""
    out: list[types.Content] = []
    for turn in turns:
        if turn.role == "tool":
            part = types.Part(
                function_response=types.FunctionResponse(
                    name=turn.name or "", response=turn.result or {}, id=turn.call_id
                )
            )
            last = out[-1] if out else None
            if last is not None and last.parts and last.parts[0].function_response is not None:
                last.parts.append(part)
            else:
                out.append(types.Content(role="user", parts=[part]))
        else:
            out.append(content(turn))
    return out


def content(turn: Turn) -> types.Content:
    """A student or model turn as Gemini content."""
    if turn.role == "model":
        parts = [types.Part(text=turn.text)] if turn.text else []
        parts += [
            types.Part(
                function_call=types.FunctionCall(name=c.name, args=c.args, id=c.call_id),
                thought_signature=c.signature,
            )
            for c in turn.calls
        ]
        return types.Content(role="model", parts=parts)
    return types.Content(role="user", parts=[types.Part(text=turn.text)])


def builtin_tool(name: str) -> types.Tool:
    """A Gemini built-in tool by name. Code execution with JSON output was checked live on
    gemini-3.8-flash in Vertex `global` on 11 Dec 2026 (B24)."""
    if name == "code_execution":
        return types.Tool(code_execution=types.ToolCodeExecution())
    raise ValueError(f"no built-in tool {name!r}")


def to_response(response: types.GenerateContentResponse) -> ProviderResponse:
    usage = response.usage_metadata or types.GenerateContentResponseUsageMetadata()
    candidate = response.candidates[0] if response.candidates else None
    if candidate is not None and candidate.finish_reason is not None:
        finish = candidate.finish_reason.name
    elif response.prompt_feedback is not None and response.prompt_feedback.block_reason:
        finish = "BLOCKED"  # the prompt itself was refused: no candidate at all
    else:
        finish = "FINISH_REASON_UNSPECIFIED"
    texts = (
        [p.text for p in (candidate.content.parts or []) if p.text and not p.thought]
        if (candidate is not None and candidate.content is not None)
        else []
    )
    return ProviderResponse(
        text="".join(texts),
        finish_reason=finish,
        input_tokens=usage.prompt_token_count or 0,
        cached_tokens=usage.cached_content_token_count or 0,
        output_tokens=usage.candidates_token_count or 0,
        thinking_tokens=usage.thoughts_token_count or 0,
    )
