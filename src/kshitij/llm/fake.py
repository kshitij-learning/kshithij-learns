"""A provider that never leaves the process: scripted for tests, canned for local dev
(baseline §14: docker compose runs without a cloud account).

It also plays the Batch API and explicit context caches: a job reports `running` for
`batch_polls` polls and then `batch_final_state`; a request that names a live cache is
billed as if the cached tokens were part of its input, as Vertex reports them.
"""

import datetime
import hashlib
import json
import random
from collections.abc import Callable
from dataclasses import dataclass, field, replace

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
)

Script = Callable[[ProviderRequest], ProviderResponse]
Dialogue = Callable[[ConverseRequest], ConverseResponse]


def plain_reply(request: ConverseRequest) -> ConverseResponse:
    """A canned tutor turn for local dev without a cloud account (B43): look at the student's
    recent answers, then answer citing the first id they returned (or [[none]])."""
    last = request.turns[-1] if request.turns else None
    if request.tools and (last is None or last.role == "user"):
        call = ToolCall("get_my_recent_reports", {"limit": 5}, "fake-1")
        return ConverseResponse("", "STOP", 100, 0, 10, 0, calls=(call,))
    ids = [i for t in request.turns if t.role == "tool" for i in (t.result or {}).get("ids", [])]
    text = (
        f"This is the fake tutor. I looked at your recent answers. [[{ids[0]}]]"
        if ids
        else "[[none]]"
    )
    return ConverseResponse(text, "STOP", 100, 0, len(text) // 4, 0)


AUTHOR_MODEL = "gemini-4-argon"


def build_dummy(request: ProviderRequest) -> str:
    """B18's dummy contract, played so its exit runs locally: the first answer breaks both
    rules, the repair fixes one, the escalation passes; a "stubborn" entity never passes."""
    if "stubborn" in request.prompt:
        return json.dumps({"title": "", "summary": "no"})
    if request.model == AUTHOR_MODEL:
        return json.dumps(
            {"title": "Domain of a function", "summary": "Every condition on x must hold."}
        )
    if "[[build_repair]]" in request.prompt:
        return json.dumps({"title": "Domain of a function", "summary": "Too short"})
    return json.dumps({"title": "", "summary": "Too short"})


def canned(request: ProviderRequest) -> ProviderResponse:
    """Valid-looking output of a plausible size: '{}' for schema calls, a sentence otherwise."""
    if "[[build_dummy]]" in request.prompt:
        text = build_dummy(request)
    else:
        text = "{}" if request.response_schema else "This is a fake model response."
    return ProviderResponse(text, "STOP", len(request.prompt) // 4, 0, len(text) // 4, 0)


def tokens_of(text: str) -> int:
    return len(text) // 4


@dataclass
class FakeJob:
    requests: dict[str, ProviderRequest]
    polls: int = 0
    lost: set[str] = field(default_factory=set)


class FakeProvider:
    def __init__(self, script: Script = canned) -> None:
        self.script = script
        self.requests: list[ProviderRequest] = []
        self.caches: dict[str, CacheHandle] = {}
        self.jobs: dict[str, FakeJob] = {}
        self.batch_polls = 1
        self.batch_final_state: BatchState = "succeeded"
        self.embeds: list[EmbedRequest] = []
        self.embed_script: Callable[[EmbedRequest], EmbedResponse] | None = None
        self.lose_labels: set[str] = set()  # results the provider "drops" from the output
        self.now: Callable[[], datetime.datetime] = lambda: datetime.datetime.now(datetime.UTC)
        self.dialogue: Dialogue = plain_reply
        self.conversations: list[ConverseRequest] = []

    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        self.requests.append(request)
        response = self.script(request)
        cache = self.caches.get(request.cached_content or "")
        if cache is not None and response.cached_tokens == 0:
            response = replace(
                response,
                input_tokens=response.input_tokens + cache.tokens,
                cached_tokens=cache.tokens,
            )
        return response

    async def converse(self, request: ConverseRequest) -> ConverseResponse:
        self.conversations.append(request)
        return self.dialogue(request)

    async def count_tokens(self, model: str, location: str, text: str) -> int:
        return tokens_of(text)

    async def embed(self, request: EmbedRequest) -> EmbedResponse:
        self.embeds.append(request)
        if self.embed_script is not None:
            return self.embed_script(request)
        return EmbedResponse(
            fake_vector(request.text, request.task_type, request.dimensions),
            max(1, tokens_of(request.text)),
        )

    async def create_cache(
        self, model: str, location: str, text: str, ttl_seconds: int
    ) -> CacheHandle:
        name = f"fake-cache-{len(self.caches) + 1}"
        expires = self.now() + datetime.timedelta(seconds=ttl_seconds)
        self.caches[name] = CacheHandle(name, tokens_of(text), expires)
        return self.caches[name]

    async def update_cache(self, location: str, name: str, ttl_seconds: int) -> datetime.datetime:
        handle = self._cache(name)
        expires = self.now() + datetime.timedelta(seconds=ttl_seconds)
        self.caches[name] = replace(handle, expires_at=expires)
        return expires

    async def delete_cache(self, location: str, name: str) -> None:
        self._cache(name)
        del self.caches[name]

    def _cache(self, name: str) -> CacheHandle:
        if name not in self.caches:
            raise ProviderError(404, False, f"no cache {name}")
        return self.caches[name]

    async def submit_batch(
        self, batch_id: str, model: str, location: str, requests: dict[str, ProviderRequest]
    ) -> str:
        name = f"fake-batch-{len(self.jobs) + 1}"
        self.jobs[name] = FakeJob(dict(requests), lost=set(self.lose_labels))
        return name

    async def batch_state(self, location: str, job: str) -> BatchState:
        fake = self.jobs[job]
        fake.polls += 1
        return "running" if fake.polls <= self.batch_polls else self.batch_final_state

    async def batch_results(
        self, location: str, job: str, requests: dict[str, ProviderRequest]
    ) -> BatchResults:
        results: BatchResults = {}
        for label, request in self.jobs[job].requests.items():
            if label in self.jobs[job].lost:
                continue
            try:
                results[label] = self.script(request)
            except ProviderError as exc:
                results[label] = exc
        return results


def fake_vector(text: str, task_type: str, dimensions: int) -> list[float]:
    """Deterministic and deliberately not unit length, so normalisation is exercised. Same
    text and task type, same vector; no meaning beyond that."""
    seed = int.from_bytes(hashlib.sha256(f"{task_type}|{text}".encode()).digest()[:8], "big")
    rng = random.Random(seed)  # noqa: S311 - test data, not security
    return [rng.uniform(-2.0, 2.0) for _ in range(dimensions)]


def json_response(payload: object, **tokens: int) -> ProviderResponse:
    """A finished response carrying `payload` as JSON, for scripting."""
    counts = {"input_tokens": 100, "cached_tokens": 0, "output_tokens": 20, "thinking_tokens": 0}
    counts.update(tokens)
    return ProviderResponse(text=json.dumps(payload), finish_reason="STOP", **counts)
