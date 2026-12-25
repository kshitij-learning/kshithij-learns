"""The tutor's guards (baseline §6.3, §8; B32 decision 4): grounding, Model Armor, the fixed
replies.

The output guard runs on the whole answer before any of it is streamed. A reply passes only
if it cites at least one id, and every id it cites came back from a tool in this
conversation; otherwise the student gets the fixed "explain your own work" reply. Model
Armor screens the student's message and the reply, and fails closed: if it cannot answer,
the tutor declines politely (§7.1).
"""

import asyncio
import re
from dataclasses import dataclass
from typing import Any, Protocol

from kshitij.content.cards import balanced_latex
from kshitij.kernel.events import breaker_moved
from kshitij.resilience import BreakerPolicy, CircuitBreaker, with_timeout

CITATION = re.compile(r"\s*\[\[([a-z]+:[A-Za-z0-9_.:-]+|none)\]\]")

# The fixed replies (§7.3: the tutor returns a fixed message when a cap or a guard stops it).
DECLINE = (
    "I can only explain your own practice: your answers, report cards, concepts and gaps. "
    "Try asking about a question you answered, or open a topic to practise."
)
BLOCKED = "I can't help with that message. Let's keep to your own practice."
LIMIT = "You've reached today's limit of tutor messages. It resets at midnight."
BUDGET = "The tutor is resting for today. Your report cards are all still there."
FALLBACK = "The tutor can't answer right now. Your report cards are still there."


@dataclass(frozen=True)
class Grounded:
    text: str
    citations: tuple[str, ...]


def why_not(reply: str, allowed: set[str]) -> str:
    """Why a reply failed grounding, for the log and the span (never the reply itself)."""
    cited = [m.group(1) for m in CITATION.finditer(reply)]
    if not cited:
        return "no citation"
    if "none" in cited:
        return "said none"
    unknown = [c for c in cited if c not in allowed]
    return f"cited unknown {unknown[:3]}" if unknown else "unbalanced LaTeX"


def ground(reply: str, allowed: set[str]) -> Grounded | None:
    """The reply without its citation markers, if every claim it cites is backed; else None.
    A reply that cites nothing, cites an id no tool returned, says [[none]], or carries
    unbalanced LaTeX does not pass."""
    cited = [m.group(1) for m in CITATION.finditer(reply)]
    if not cited or "none" in cited or any(c not in allowed for c in cited):
        return None
    text = re.sub(r"[ \t]+\n", "\n", CITATION.sub("", reply)).strip()
    text = re.sub(r",([.;:!?])", r"\1", re.sub(r"\s+([.,;:!?])", r"\1", text))
    try:
        balanced_latex(text)
    except ValueError:
        return None
    return Grounded(text, tuple(dict.fromkeys(cited)))


class Screen(Protocol):
    """Model Armor's two checks: True means the text may pass."""

    async def prompt_ok(self, text: str) -> bool: ...

    async def response_ok(self, text: str) -> bool: ...


class NoScreen:
    """Local dev and tests without a template: everything passes."""

    async def prompt_ok(self, text: str) -> bool:
        return True

    async def response_ok(self, text: str) -> bool:
        return True


ARMOR_TIMEOUT = 2.0  # seconds; §7.1 sets 500 ms, measured live in B32 (see REVIEW)


class ModelArmor:
    """Model Armor through its regional REST endpoint, behind its own breaker. Any failure
    (timeout, error, open breaker) counts as "blocked": the tutor fails closed."""

    def __init__(self, template: str, timeout: float = ARMOR_TIMEOUT) -> None:
        self.template = template
        location = template.split("/")[3]
        self.base = f"https://modelarmor.{location}.rep.googleapis.com/v1/{template}"
        self.timeout = timeout
        self.breaker = CircuitBreaker("model-armor", BreakerPolicy(), on_transition=breaker_moved)
        self._session: Any = None

    def _post(self, verb: str, body: dict[str, Any]) -> dict[str, Any]:  # pragma: no cover
        if self._session is None:
            import google.auth
            from google.auth.transport.requests import AuthorizedSession

            credentials, _ = google.auth.default(
                scopes=["https://www.googleapis.com/auth/cloud-platform"]
            )
            self._session = AuthorizedSession(credentials)  # type: ignore[no-untyped-call]
        reply = self._session.post(f"{self.base}:{verb}", json=body, timeout=self.timeout)
        reply.raise_for_status()
        result: dict[str, Any] = reply.json()
        return result

    async def _passes(self, verb: str, body: dict[str, Any]) -> bool:
        async def ask() -> dict[str, Any]:
            return await asyncio.to_thread(self._post, verb, body)

        try:
            reply = await self.breaker.call(lambda: with_timeout("model-armor", self.timeout, ask))
        except Exception:  # fail closed on any failure (§7.1)
            return False
        return verdict(reply)

    async def prompt_ok(self, text: str) -> bool:
        return await self._passes("sanitizeUserPrompt", {"userPromptData": {"text": text}})

    async def response_ok(self, text: str) -> bool:
        return await self._passes("sanitizeModelResponse", {"modelResponseData": {"text": text}})


def verdict(reply: dict[str, Any]) -> bool:
    """True when Model Armor found nothing to stop."""
    result = reply.get("sanitizationResult", {})
    return bool(result.get("filterMatchState") == "NO_MATCH_FOUND")
