"""Vertex AI through the google-genai SDK (D12). The only module that imports the SDK."""

import httpx
from google import genai
from google.genai import errors, types

from kshitij.llm.types import ProviderError, ProviderRequest, ProviderResponse

RETRYABLE_STATUS = frozenset({408, 429})


class VertexProvider:
    def __init__(self, project: str) -> None:
        self.project = project
        self._clients: dict[str, genai.Client] = {}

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
        )
        try:
            response = await self._client(request.location).aio.models.generate_content(
                model=request.model, contents=request.prompt, config=config
            )
        except errors.APIError as exc:
            retryable = exc.code in RETRYABLE_STATUS or exc.code >= 500
            raise ProviderError(exc.code, retryable, f"vertex {exc.code}: {exc.message}") from exc
        except httpx.TransportError as exc:
            raise ProviderError(None, True, f"vertex unreachable: {exc}") from exc
        return to_response(response)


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
