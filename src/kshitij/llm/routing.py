"""Tier → model routing, loaded from routing.toml and validated at startup."""

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import Field

from kshitij.kernel.models import StrictModel

Tier = Literal["reason", "fill", "author", "chat"]
ROUTING_FILE = Path(__file__).with_name("routing.toml")


class Route(StrictModel):
    model: str
    thinking_level: Literal["minimal", "low", "medium", "high"] | None = None
    max_concurrent: int = Field(ge=1)
    max_output_tokens: int = Field(ge=1)


class Routing(StrictModel):
    tiers: dict[Tier, Route]


def load_routing(path: Path = ROUTING_FILE) -> dict[Tier, Route]:
    routing = Routing.model_validate(tomllib.loads(path.read_text()))
    missing = {"reason", "fill", "author", "chat"} - set(routing.tiers)
    if missing:
        raise ValueError(f"routing has no route for: {', '.join(sorted(missing))}")
    return routing.tiers
