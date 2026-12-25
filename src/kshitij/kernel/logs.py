"""JSON logs in Cloud Logging's structured format, correlated with traces (baseline §10).

Never log personal data or prompt bodies; log ids.
"""

import datetime
import json
import logging
import sys
from typing import Any

from opentelemetry import trace

from kshitij.kernel.config import Settings


class CloudJsonFormatter(logging.Formatter):
    def __init__(self, project: str) -> None:
        super().__init__()
        self.project = project

    def format(self, record: logging.LogRecord) -> str:
        created = datetime.datetime.fromtimestamp(record.created, datetime.UTC)
        entry: dict[str, Any] = {
            "severity": record.levelname,
            "message": record.getMessage(),
            "logger": record.name,
            "time": created.isoformat(),
        }
        context = trace.get_current_span().get_span_context()
        if context.is_valid:
            trace_id = format(context.trace_id, "032x")
            entry["trace_id"] = trace_id
            entry["logging.googleapis.com/trace"] = f"projects/{self.project}/traces/{trace_id}"
            entry["logging.googleapis.com/spanId"] = format(context.span_id, "016x")
        if (event := getattr(record, "event", None)) is not None:  # kernel/events.py
            entry["event"] = event
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


def configure_logging(settings: Settings) -> None:
    """Install one JSON handler on the root logger, replacing an earlier one if present."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        if isinstance(handler.formatter, CloudJsonFormatter):
            root.removeHandler(handler)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(CloudJsonFormatter(settings.gcp_project))
    root.addHandler(handler)
    root.setLevel(settings.log_level)
