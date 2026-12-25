"""Events the dashboards and alerts count (baseline §10; B51).

One structured log line each, which Cloud Logging turns into metrics
(infra/gcp/log_metrics.tf). An event holds ids, names and numbers only: never text a person
wrote, a prompt, or anything about who a student is.

| Event | Fields |
|---|---|
| request | route, status, ms |
| model_call | service, task, tier, model, status, ms, cost_usd |
| breaker | breaker, state |
| budget | service, percent, spent_usd, cap_usd |
| tutor_reply | outcome, first_text_ms, ms, tool_steps, model_calls |
| review_digest | pending, oldest_days |
"""

import logging

log = logging.getLogger("kshitij.events")
log.setLevel(logging.INFO)  # the alerts rest on these, whatever level the rest logs at


def emit(name: str, **fields: str | int | float | None) -> None:
    log.info(name, extra={"event": {"name": name, **fields}})


def breaker_moved(name: str, _: str, new: str) -> None:
    """A circuit breaker's `on_transition`."""
    emit("breaker", breaker=name, state=str(new))
