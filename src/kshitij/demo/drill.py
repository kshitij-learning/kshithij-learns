"""Synthetic breaches for the alerts (B51 test: "alert rules fire on synthetic breach")."""

from typing import Literal

from kshitij.kernel.events import emit

Alert = Literal[
    "availability",
    "report-latency",
    "tutor-latency",
    "schema-valid",
    "budget",
    "breaker-open",
    "review-queue",
]


class DrillFailure(RuntimeError):
    pass


def breach(alert: Alert) -> int:
    """Emit enough events to cross the alert's line; returns how many."""
    match alert:
        case "availability":
            raise DrillFailure("alert drill: this 500 is deliberate")
        case "report-latency":
            for _ in range(30):
                emit("request", route="/v1/reports/{answer_id}", status=200, ms=900.0)
            return 30
        case "tutor-latency":
            for _ in range(10):
                emit("tutor_reply", outcome="answered", first_text_ms=25000, ms=25000,
                     tool_steps=0, model_calls=0)  # fmt: skip
            return 10
        case "schema-valid":
            for _ in range(20):
                emit("model_call", service="drill", task="drill", tier="fill", model="drill",
                     status="schema_invalid", ms=1, cost_usd=0.0)  # fmt: skip
            return 20
        case "budget":
            emit("budget", service="drill", percent=100, spent_usd=0.0, cap_usd=0.0)
            return 1
        case "breaker-open":
            for _ in range(5):
                emit("breaker", breaker="drill", state="open")
            return 5
        case "review-queue":
            emit("review_digest", pending=1, oldest_days=99.0)
            return 1
