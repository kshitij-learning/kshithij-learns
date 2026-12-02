"""The Vertex adapter's Batch API and context-cache calls (B04b), with the SDK and Cloud
Storage replaced by fakes. The live smoke covers the real services."""

import datetime
import json
from types import SimpleNamespace
from typing import Any

import pytest
from google.genai import errors, types

from kshitij.llm import vertex
from kshitij.llm.types import EmbedRequest, ProviderError, ProviderRequest

REQUEST = ProviderRequest(
    "gemini-3.5-flash-lite", "global", "Add 2 and 3.", {"type": "object"}, "low", 64
)
EXPIRES = datetime.datetime(2026, 11, 25, 13, tzinfo=datetime.UTC)


class Recorder:
    """Stands in for one SDK namespace (models, caches, batches): records calls, returns or
    raises the scripted outcome for each method."""

    def __init__(self, **outcomes: Any) -> None:
        self.outcomes = outcomes
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def __getattr__(self, name: str) -> Any:
        async def method(**kwargs: Any) -> Any:
            self.calls.append((name, kwargs))
            outcome = self.outcomes[name]
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        return method


def provider_with(
    monkeypatch: pytest.MonkeyPatch, bucket: str | None = "b", **namespaces: Recorder
) -> vertex.VertexProvider:
    provider = vertex.VertexProvider("proj", bucket)
    client = SimpleNamespace(aio=SimpleNamespace(**namespaces))
    monkeypatch.setattr(provider, "_client", lambda location: client)
    return provider


class FakeStorage:
    def __init__(self, files: dict[str, str] | None = None) -> None:
        self.files = dict(files or {})

    def bucket(self, name: str) -> Any:
        storage = self

        class Bucket:
            def blob(self, path: str) -> Any:
                class Blob:
                    def upload_from_string(self, data: str, content_type: str) -> None:
                        storage.files[f"{name}/{path}"] = data

                return Blob()

        return Bucket()

    def list_blobs(self, bucket: str, prefix: str) -> list[Any]:
        return [
            SimpleNamespace(name=path.split("/", 1)[1], download_as_text=lambda text=text: text)
            for path, text in self.files.items()
            if path.startswith(f"{bucket}/{prefix}")
        ]


# --- request and result formats --------------------------------------------------------------


def test_a_batch_line_carries_our_label_and_the_generation_settings() -> None:
    line = vertex.batch_line("i7", REQUEST)

    assert line == {
        "request": {
            "contents": [{"role": "user", "parts": [{"text": "Add 2 and 3."}]}],
            "generationConfig": {
                "maxOutputTokens": 64,
                "thinkingConfig": {"thinkingLevel": "LOW"},
                "responseMimeType": "application/json",
                "responseJsonSchema": {"type": "object"},
            },
            "labels": {"kshitij_item": "i7"},
        }
    }
    plain = vertex.batch_line("i0", ProviderRequest("m", "global", "hi", None, None, 8))
    assert plain["request"]["generationConfig"] == {"maxOutputTokens": 8}


OK_RESPONSE = {
    "candidates": [{"content": {"parts": [{"text": '{"answer": 5}'}]}, "finishReason": "STOP"}],
    "usageMetadata": {"promptTokenCount": 12, "candidatesTokenCount": 4},
}


def test_output_lines_are_matched_by_label_then_by_prompt() -> None:
    labelled = {
        "request": {"labels": {"kshitij_item": "i3"}},
        "status": "",
        "response": OK_RESPONSE,
    }
    unlabelled = {
        "request": {"contents": [{"role": "user", "parts": [{"text": "Add 2 and 3."}]}]},
        "response": OK_RESPONSE,
    }

    label, outcome = vertex.parse_line(labelled, {})
    assert label == "i3"
    assert outcome.text == '{"answer": 5}'  # type: ignore[union-attr]
    assert outcome.input_tokens == 12  # type: ignore[union-attr]
    assert vertex.parse_line(unlabelled, {"Add 2 and 3.": "i9"})[0] == "i9"
    assert vertex.parse_line({"request": {}, "response": {}}, {})[0] is None


@pytest.mark.parametrize(
    ("status", "code", "retryable"),
    [
        ('Bad Request: {"error": {"code": 400, "message": "Please use a valid role"}}', 400, False),
        ('{"error": {"code": 429, "message": "quota"}}', 429, True),
        ("Internal error", None, True),
    ],
)
def test_a_failed_line_becomes_a_classified_error(
    status: str, code: int | None, retryable: bool
) -> None:
    _, outcome = vertex.parse_line(
        {"request": {"labels": {"kshitij_item": "i0"}}, "status": status, "response": {}}, {}
    )

    assert isinstance(outcome, ProviderError)
    assert (outcome.status, outcome.retryable) == (code, retryable)


# --- batch jobs --------------------------------------------------------------------------------


async def test_submit_uploads_the_requests_and_creates_the_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    batches = Recorder(
        create=SimpleNamespace(name="projects/p/locations/global/batchPredictionJobs/1")
    )
    provider = provider_with(monkeypatch, batches=batches)
    storage = FakeStorage()
    provider._storage_client = storage

    job = await provider.submit_batch("abc", "gemini-3.5-flash-lite", "global", {"i0": REQUEST})

    assert job.endswith("batchPredictionJobs/1")
    uploaded = storage.files["b/batches/abc/input.jsonl"]
    assert json.loads(uploaded) == vertex.batch_line("i0", REQUEST)
    _, kwargs = batches.calls[0]
    assert kwargs["src"] == "gs://b/batches/abc/input.jsonl"
    assert kwargs["config"].dest == "gs://b/batches/abc/output"


async def test_a_job_without_a_name_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = provider_with(monkeypatch, batches=Recorder(create=SimpleNamespace(name=None)))
    provider._storage_client = FakeStorage()

    with pytest.raises(ProviderError, match="without a name"):
        await provider.submit_batch("abc", "m", "global", {"i0": REQUEST})


async def test_batch_needs_a_bucket() -> None:
    with pytest.raises(ProviderError, match="KSHITIJ_LLM_BATCH_BUCKET"):
        await vertex.VertexProvider("proj").submit_batch("abc", "m", "global", {"i0": REQUEST})


@pytest.mark.parametrize(
    ("job_state", "ours"),
    [
        (types.JobState.JOB_STATE_PENDING, "queued"),
        (types.JobState.JOB_STATE_RUNNING, "running"),
        (types.JobState.JOB_STATE_PAUSED, "running"),
        (types.JobState.JOB_STATE_SUCCEEDED, "succeeded"),
        (types.JobState.JOB_STATE_PARTIALLY_SUCCEEDED, "partially_succeeded"),
        (types.JobState.JOB_STATE_EXPIRED, "expired"),
        (None, "queued"),
    ],
)
async def test_job_states_map_to_ours(
    monkeypatch: pytest.MonkeyPatch, job_state: types.JobState | None, ours: str
) -> None:
    provider = provider_with(monkeypatch, batches=Recorder(get=SimpleNamespace(state=job_state)))

    assert await provider.batch_state("global", "job") == ours


async def test_results_are_read_from_every_output_file(monkeypatch: pytest.MonkeyPatch) -> None:
    job = SimpleNamespace(dest=SimpleNamespace(gcs_uri="gs://b/batches/abc/output"))
    provider = provider_with(monkeypatch, batches=Recorder(get=job))
    ok = {"request": {"labels": {"kshitij_item": "i0"}}, "response": OK_RESPONSE}
    failed = {"request": {"labels": {"kshitij_item": "i1"}}, "status": '{"code": 503}'}
    provider._storage_client = FakeStorage(
        {
            "b/batches/abc/output/prediction-1/predictions.jsonl": json.dumps(ok) + "\n\n",
            "b/batches/abc/output/prediction-1/more.jsonl": json.dumps(failed),
            "b/batches/abc/output/prediction-1/README.txt": "not results",
            "b/batches/abc/input.jsonl": "{}",
        }
    )

    results = await provider.batch_results("global", "job", {"i0": REQUEST})

    assert set(results) == {"i0", "i1"}
    assert results["i0"].text == '{"answer": 5}'  # type: ignore[union-attr]
    assert isinstance(results["i1"], ProviderError)


async def test_a_job_without_an_output_location_is_an_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = provider_with(monkeypatch, batches=Recorder(get=SimpleNamespace(dest=None)))

    with pytest.raises(ProviderError, match="no output location"):
        await provider.batch_results("global", "job", {})


def test_the_storage_client_is_made_once(monkeypatch: pytest.MonkeyPatch) -> None:
    from google.cloud import storage  # type: ignore[attr-defined,import-untyped,unused-ignore]

    made: list[str] = []

    def client(project: str) -> object:
        made.append(project)
        return object()

    monkeypatch.setattr(storage, "Client", client)
    provider = vertex.VertexProvider("proj", "b")

    assert provider._storage() is provider._storage()
    assert made == ["proj"]


# --- context caches ----------------------------------------------------------------------------


def cache(**fields: Any) -> types.CachedContent:
    base: dict[str, Any] = {
        "name": "projects/p/locations/global/cachedContents/9",
        "expire_time": EXPIRES,
        "usage_metadata": {"total_token_count": 5000},
    }
    return types.CachedContent.model_validate({**base, **fields})


async def test_caches_are_created_updated_and_deleted(monkeypatch: pytest.MonkeyPatch) -> None:
    caches = Recorder(create=cache(), update=cache(), delete=None)
    models = Recorder(count_tokens=types.CountTokensResponse(total_tokens=5001))
    provider = provider_with(monkeypatch, caches=caches, models=models)

    handle = await provider.create_cache("gemini-3.5-flash-lite", "global", "table", 600)
    expires = await provider.update_cache("global", handle.name, 1200)
    await provider.delete_cache("global", handle.name)

    assert (handle.tokens, handle.expires_at, expires) == (5000, EXPIRES, EXPIRES)
    assert await provider.count_tokens("m", "global", "table") == 5001
    assert [name for name, _ in caches.calls] == ["create", "update", "delete"]
    assert caches.calls[0][1]["config"].ttl == "600s"
    assert caches.calls[1][1]["config"].ttl == "1200s"


@pytest.mark.parametrize("missing", ["name", "expire_time", "usage_metadata"])
async def test_an_incomplete_cache_is_an_error(
    monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    provider = provider_with(monkeypatch, caches=Recorder(create=cache(**{missing: None})))

    with pytest.raises(ProviderError, match="incomplete"):
        await provider.create_cache("m", "global", "t", 600)


async def test_an_update_without_an_expiry_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = provider_with(monkeypatch, caches=Recorder(update=cache(expire_time=None)))

    with pytest.raises(ProviderError, match="without an expiry"):
        await provider.update_cache("global", "c", 600)


async def test_cache_errors_are_classified(monkeypatch: pytest.MonkeyPatch) -> None:
    refused = errors.ClientError(400, {"error": {"message": "too small"}})
    provider = provider_with(monkeypatch, caches=Recorder(create=refused))

    with pytest.raises(ProviderError) as raised:
        await provider.create_cache("m", "global", "t", 600)
    assert (raised.value.status, raised.value.retryable) == (400, False)


async def test_a_cached_request_names_its_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    answer = types.GenerateContentResponse.model_validate(OK_RESPONSE)
    models = Recorder(generate_content=answer)
    provider = provider_with(monkeypatch, models=models)

    await provider.generate(ProviderRequest("m", "global", "q", None, None, 8, "caches/9"))

    assert models.calls[0][1]["config"].cached_content == "caches/9"


# --- embeddings (B05) --------------------------------------------------------------------------


async def test_an_embedding_request_sets_task_size_title_and_no_truncation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answer = types.EmbedContentResponse.model_validate(
        {"embeddings": [{"values": [0.5, 0.5], "statistics": {"token_count": 7}}]}
    )
    models = Recorder(embed_content=answer)
    provider = provider_with(monkeypatch, models=models)

    done = await provider.embed(
        EmbedRequest("gemini-embedding-001", "global", "Domain", "RETRIEVAL_DOCUMENT", 2, "D")
    )

    assert (done.values, done.tokens) == ([0.5, 0.5], 7)
    config = models.calls[0][1]["config"]
    assert (config.task_type, config.output_dimensionality, config.title, config.auto_truncate) == (
        "RETRIEVAL_DOCUMENT",
        2,
        "D",
        False,
    )


@pytest.mark.parametrize("body", [{"embeddings": []}, {"embeddings": [{"values": []}]}, {}])
async def test_an_empty_embedding_is_an_error(
    monkeypatch: pytest.MonkeyPatch, body: dict[str, Any]
) -> None:
    models = Recorder(embed_content=types.EmbedContentResponse.model_validate(body))
    provider = provider_with(monkeypatch, models=models)

    with pytest.raises(ProviderError, match="no embedding"):
        await provider.embed(EmbedRequest("m", "global", "x", "RETRIEVAL_QUERY", 2))


async def test_an_embedding_without_statistics_counts_no_tokens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answer = types.EmbedContentResponse.model_validate({"embeddings": [{"values": [1.0]}]})
    provider = provider_with(monkeypatch, models=Recorder(embed_content=answer))

    done = await provider.embed(EmbedRequest("m", "global", "x", "RETRIEVAL_QUERY", 1))

    assert done.tokens == 0


# --- B32: conversations with tools -----------------------------------------------------------


async def test_converse_declares_tools_and_returns_calls_with_their_signatures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from kshitij.llm.types import ConverseRequest, ToolCall, ToolSpec, Turn

    call_part = types.Part(
        function_call=types.FunctionCall(name="get_probe", args={"misconception_id": "M"}, id="c1"),
        thought_signature=b"sig",
    )
    response = types.GenerateContentResponse(
        candidates=[
            types.Candidate(
                content=types.Content(
                    role="model", parts=[types.Part(text="Let me look."), call_part]
                ),
                finish_reason=types.FinishReason.STOP,
            )
        ],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=120, candidates_token_count=9
        ),
    )
    models = Recorder(generate_content=response)
    provider = provider_with(monkeypatch, models=models)
    request = ConverseRequest(
        "gemini-3.5-flash-lite",
        "global",
        "You are the tutor.",
        (
            Turn("user", "Why?"),
            Turn("model", calls=(ToolCall("get_my_gap_profile", {}, "c0", b"s0"),)),
            Turn("tool", name="get_my_gap_profile", result={"ids": []}),
        ),
        (ToolSpec("get_probe", "The probe.", {"type": "object"}),),
        "low",
        1024,
    )

    out = await provider.converse(request)

    assert out.text == "Let me look."
    assert out.calls == (ToolCall("get_probe", {"misconception_id": "M"}, "c1", b"sig"),)
    assert (out.input_tokens, out.output_tokens, out.finish_reason) == (120, 9, "STOP")
    sent = models.calls[0][1]
    config = sent["config"]
    assert config.system_instruction == "You are the tutor."
    assert config.tools[0].function_declarations[0].name == "get_probe"
    assert config.automatic_function_calling.disable is True
    roles = [c.role for c in sent["contents"]]
    assert roles == ["user", "model", "user"]
    assert sent["contents"][1].parts[0].thought_signature == b"s0"
    assert sent["contents"][2].parts[0].function_response.name == "get_my_gap_profile"
    await provider.converse(
        ConverseRequest("m", "global", "s", (Turn("user", "hi"),), (), None, 64)
    )
    assert models.calls[1][1]["config"].tools is None  # no tools offered, none declared


def test_results_of_calls_made_together_go_back_together() -> None:
    from kshitij.llm.types import ToolCall, Turn

    out = vertex.contents(
        (
            Turn("user", "Why?"),
            Turn("model", calls=(ToolCall("a", {}, "c1", b"s"), ToolCall("b", {}, "c2"))),
            Turn("tool", name="a", result={"ids": []}, call_id="c1"),
            Turn("tool", name="b", result={"ids": []}, call_id="c2"),
            Turn("model", "Done."),
        )
    )

    assert [c.role for c in out] == ["user", "model", "user", "model"]
    responses = [p.function_response for p in out[2].parts or []]
    assert [(r.name, r.id) for r in responses if r] == [("a", "c1"), ("b", "c2")]
