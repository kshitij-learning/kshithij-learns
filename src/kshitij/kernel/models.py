"""Base model for every request and response body (D1: unknown fields are rejected), and the
money type every response uses."""

from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, PlainSerializer


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _plain(amount: Decimal) -> str:
    """Plain decimal notation, no trailing zeros: 0.0000006, not 6.0E-7; 0, not 0E-8."""
    text = format(amount.normalize(), "f")
    return "0" if amount == 0 else text


# US dollars in a response: a JSON string, so no precision is lost to floating point.
Usd = Annotated[Decimal, PlainSerializer(_plain, return_type=str, when_used="json")]
