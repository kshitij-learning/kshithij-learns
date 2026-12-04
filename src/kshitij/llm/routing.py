"""Tier → model routing, loaded from routing.toml and validated at startup."""

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import Field

from kshitij.kernel.models import StrictModel

Tier = Literal["reason", "fill", "author", "chat"]
ThinkingLevel = Literal["minimal", "low", "medium", "high"]
ROUTING_FILE = Path(__file__).with_name("routing.toml")


class Route(StrictModel):
    model: str
    thinking_level: ThinkingLevel | None = None
    max_concurrent: int = Field(ge=1)
    max_output_tokens: int = Field(ge=1)


class EmbeddingRoute(StrictModel):
    """The embedding model (B05): one text per request, so concurrency is the throughput."""

    model: str
    # Embeddings have their own endpoint: gemini-embedding-001 is not served on `global`.
    location: str
    dimensions: int = Field(ge=1)
    max_concurrent: int = Field(ge=1)


class Routing(StrictModel):
    tiers: dict[Tier, Route]
    embedding: EmbeddingRoute | None = None


def load_routing(path: Path = ROUTING_FILE) -> dict[Tier, Route]:
    routing = Routing.model_validate(tomllib.loads(path.read_text()))
    missing = {"reason", "fill", "author", "chat"} - set(routing.tiers)
    if missing:
        raise ValueError(f"routing has no route for: {', '.join(sorted(missing))}")
    return routing.tiers


def load_embedding_route(path: Path = ROUTING_FILE) -> EmbeddingRoute:
    routing = Routing.model_validate(tomllib.loads(path.read_text()))
    if routing.embedding is None:
        raise ValueError("routing has no [embedding] section")
    return routing.embedding
