"""A provider that never leaves the process: scripted for tests, canned for local dev
(baseline §14: docker compose runs without a cloud account)."""

import json
from collections.abc import Callable

from kshitij.llm.types import ProviderRequest, ProviderResponse

Script = Callable[[ProviderRequest], ProviderResponse]


def canned(request: ProviderRequest) -> ProviderResponse:
    """Valid-looking output of a plausible size: '{}' for schema calls, a sentence otherwise."""
    text = "{}" if request.response_schema else "This is a fake model response."
    return ProviderResponse(text, "STOP", len(request.prompt) // 4, 0, len(text) // 4, 0)


class FakeProvider:
    def __init__(self, script: Script = canned) -> None:
        self.script = script
        self.requests: list[ProviderRequest] = []

    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        self.requests.append(request)
        return self.script(request)


def json_response(payload: object, **tokens: int) -> ProviderResponse:
    """A finished response carrying `payload` as JSON, for scripting."""
    counts = {"input_tokens": 100, "cached_tokens": 0, "output_tokens": 20, "thinking_tokens": 0}
    counts.update(tokens)
    return ProviderResponse(text=json.dumps(payload), finish_reason="STOP", **counts)
