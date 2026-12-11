"""The provider contract and the gateway's typed failures."""

import datetime
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal, Protocol


@dataclass(frozen=True)
class Document:
    """A file sent with the prompt, ahead of it (B12: a paper's pages as a PDF)."""

    mime_type: str
    data: bytes
    key: str | None = None  # a stable identity for the cache when the bytes are not stable

    @property
    def sha256(self) -> str:
        """What the cache key uses: the hash of `key` if given, else of the bytes. Poppler
        writes a fresh /ID into every cut, so the same pages cut twice differ byte for byte;
        B12 names a cut by its paper's hash and page range instead (found live, 5 Dec 2026)."""
        import hashlib

        return hashlib.sha256(self.key.encode() if self.key else self.data).hexdigest()


@dataclass(frozen=True)
class ProviderRequest:
    model: str
    location: str
    prompt: str
    response_schema: dict[str, Any] | None
    thinking_level: str | None
    max_output_tokens: int
    cached_content: str | None = None  # the provider's name for an explicit context cache
    documents: tuple[Document, ...] = ()
    # Built-in tools the model may run while answering (B24: "code_execution" for the §6.4
    # key verifier); the answer is still the final JSON.
    builtin_tools: tuple[str, ...] = ()


@dataclass(frozen=True)
class ProviderResponse:
    text: str
    finish_reason: str
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    thinking_tokens: int


@dataclass(frozen=True)
class ToolSpec:
    """A function the model may call (B32): a name, what it does, its JSON-schema input."""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    name: str
    args: dict[str, Any]
    call_id: str | None = None
    # Gemini 3 returns an opaque signature with each function call and needs it back on the
    # next turn; it is carried, never read.
    signature: bytes | None = None


@dataclass(frozen=True)
class Turn:
    """One turn of a conversation: the student's text, the model's text or tool calls, or a
    tool's result for one call."""

    role: Literal["user", "model", "tool"]
    text: str = ""
    calls: tuple[ToolCall, ...] = ()
    name: str | None = None  # the tool, for a tool turn
    result: dict[str, Any] | None = None
    call_id: str | None = None  # which call a tool turn answers


@dataclass(frozen=True)
class ConverseRequest:
    model: str
    location: str
    system: str
    turns: tuple[Turn, ...]
    tools: tuple[ToolSpec, ...]
    thinking_level: str | None
    max_output_tokens: int


@dataclass(frozen=True)
class ConverseResponse(ProviderResponse):
    calls: tuple[ToolCall, ...] = ()


# Embedding task types for gemini-embedding-001 (Vertex task-types page, 25 Nov 2026).
TaskType = Literal[
    "RETRIEVAL_DOCUMENT",
    "RETRIEVAL_QUERY",
    "SEMANTIC_SIMILARITY",
    "CLASSIFICATION",
    "CLUSTERING",
    "QUESTION_ANSWERING",
    "FACT_VERIFICATION",
]


@dataclass(frozen=True)
class EmbedRequest:
    model: str
    location: str
    text: str
    task_type: TaskType
    dimensions: int
    title: str | None = None


@dataclass(frozen=True)
class EmbedResponse:
    values: list[float]
    tokens: int


@dataclass(frozen=True)
class CacheHandle:
    """An explicit context cache as the provider reports it."""

    name: str
    tokens: int
    expires_at: datetime.datetime


# Our names for Batch API job states. pending = recorded here, not yet sent.
BatchState = Literal[
    "pending",
    "queued",
    "running",
    "succeeded",
    "partially_succeeded",
    "failed",
    "cancelled",
    "expired",
]
TERMINAL_BATCH_STATES = frozenset(
    {"succeeded", "partially_succeeded", "failed", "cancelled", "expired"}
)
# One outcome per submitted request, keyed by its label; a missing label means no result.
BatchResults = dict[str, "ProviderResponse | ProviderError"]


class Provider(Protocol):
    async def generate(self, request: ProviderRequest) -> ProviderResponse: ...

    async def converse(self, request: ConverseRequest) -> ConverseResponse: ...

    async def count_tokens(self, model: str, location: str, text: str) -> int: ...

    async def embed(self, request: EmbedRequest) -> EmbedResponse: ...

    async def create_cache(
        self, model: str, location: str, text: str, ttl_seconds: int
    ) -> CacheHandle: ...

    async def update_cache(
        self, location: str, name: str, ttl_seconds: int
    ) -> datetime.datetime: ...

    async def delete_cache(self, location: str, name: str) -> None: ...

    async def submit_batch(
        self, batch_id: str, model: str, location: str, requests: dict[str, ProviderRequest]
    ) -> str: ...

    async def batch_state(self, location: str, job: str) -> BatchState: ...

    async def batch_results(
        self, location: str, job: str, requests: dict[str, ProviderRequest]
    ) -> BatchResults: ...


# Finish reasons that mean the model's output was withheld: logged, routed to a human, and
# never retried (§7.1).
BLOCKED_REASONS = frozenset(
    {"SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "MODEL_ARMOR", "BLOCKED"}
)


class LlmError(Exception):
    """Base class for gateway failures."""

    # The ledger row of the call that failed, when the gateway made one (the B18 loop cites it).
    call_id: Any = None


class ProviderError(LlmError):
    """The provider answered with an error, or could not be reached."""

    def __init__(self, status: int | None, retryable: bool, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.retryable = retryable


class ModelBlocked(LlmError):
    def __init__(self, reason: str) -> None:
        super().__init__(f"output withheld by the model: {reason}")
        self.reason = reason


class OutputTruncated(LlmError):
    def __init__(self, max_output_tokens: int) -> None:
        super().__init__(f"output hit the {max_output_tokens}-token limit")
        self.max_output_tokens = max_output_tokens


class SchemaInvalid(LlmError):
    """The output did not match the requested schema; the B18 repair loop decides what next."""

    def __init__(self, errors: str, text: str) -> None:
        super().__init__(f"output does not match the schema: {errors}")
        self.errors = errors
        self.text = text


class BudgetExceeded(LlmError):
    def __init__(self, cap: str, limit: Decimal, spent: Decimal) -> None:
        super().__init__(f"{cap} budget of ${limit} reached (spent ${spent})")
        self.cap = cap
        self.limit = limit
        self.spent = spent


class PriceMissing(LlmError):
    """No price for this model on this date: the call is refused rather than left uncosted."""


class PromptError(LlmError):
    """Unknown prompt, bad variables, or a prompt file changed under an existing version."""


class CachingUnsupported(LlmError):
    """The model offers no explicit context caching (4 Argon caches implicitly only)."""


class CacheTooSmall(LlmError):
    def __init__(self, tokens: int, minimum: int) -> None:
        super().__init__(f"a context cache needs at least {minimum} tokens, this has {tokens}")
        self.tokens = tokens
        self.minimum = minimum


class CacheUnavailable(LlmError):
    """The cache was deleted, has expired, or belongs to another model."""


class BatchInvalid(LlmError):
    """A batch request that cannot be submitted as given (no items, duplicate keys)."""


class BatchNotFound(LlmError):
    pass


class EmbeddingInvalid(LlmError):
    """The provider returned a vector of the wrong size, or one that cannot be normalised."""


class UnknownEntity(LlmError):
    """A concept or question id that does not exist."""


class NotEmbedded(LlmError):
    """The row exists but has no vector from the current embedding model yet."""
