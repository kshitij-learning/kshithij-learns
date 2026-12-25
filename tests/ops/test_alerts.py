"""The alerts, their runbooks, their drills and the events they count stay in step (B51).

Whether an alert reaches a mailbox can only be seen in the cloud: POST
/v1/demo/alert-drill/<alert> does that (docs/RUNBOOKS.md)."""

import logging
import re
from pathlib import Path
from typing import get_args

import pytest

from kshitij.demo import drill

ROOT = Path(__file__).parents[2]
ALERTS = (ROOT / "infra/gcp/alerts.tf").read_text()
METRICS = (ROOT / "infra/gcp/log_metrics.tf").read_text()
NAMES = set(get_args(drill.Alert))


def test_every_alert_has_a_runbook_and_a_drill() -> None:
    declared = set(re.findall(r"^    ([a-z-]+)\s+= \[\"", ALERTS, re.M))
    runbooks = set(re.findall(r"^## (\S+)$", (ROOT / "docs/RUNBOOKS.md").read_text(), re.M))
    assert declared == NAMES
    assert runbooks == NAMES


def test_the_metrics_read_fields_the_events_have(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, "kshitij.events"):
        for alert in NAMES - {"availability"}:
            assert drill.breach(alert) >= 1
    seen: dict[str, set[str]] = {}
    for record in caplog.records:
        event: dict[str, object] = record.event  # type: ignore[attr-defined]
        seen.setdefault(str(event["name"]), set()).update(event)

    blocks = re.findall(
        r'filter = "\$\{local\.event\}=\\"(\w+)\\"[^\n]*\n\s+value\s+= (\S+)\n\s+labels = \[(.*)\]',
        METRICS,
    )
    assert len(blocks) == 7
    for name, value, labels in blocks:
        wanted = {v.strip('" ') for v in labels.split(",") if v}
        wanted |= {value.strip('"')} - {"null"}
        assert wanted <= seen[name], name
    for name in re.findall(r'local\.event\}=\\"(\w+)\\"', ALERTS):
        assert name in seen


def test_the_availability_drill_really_fails() -> None:
    with pytest.raises(drill.DrillFailure):
        drill.breach("availability")
