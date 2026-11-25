"""The provider contract and the gateway's typed failures."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol


@dataclass(frozen=True)
class ProviderRequest:
    model: str
    location: str
    prompt: str
    response_schema: dict[str, Any] | None
    thinking_level: str | None
    max_output_tokens: int


@dataclass(frozen=True)
class ProviderResponse:
    text: str
    finish_reason: str
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    thinking_tokens: int


class Provider(Protocol):
    async def generate(self, request: ProviderRequest) -> ProviderResponse: ...


# Finish reasons that mean the model's output was withheld: logged, routed to a human, and
# never retried (§7.1).
BLOCKED_REASONS = frozenset(
    {"SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "MODEL_ARMOR", "BLOCKED"}
)


class LlmError(Exception):
    """Base class for gateway failures."""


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
