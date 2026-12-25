"""Configuration rules, structured logs and trace propagation."""

import json
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import ValidationError

from kshitij.kernel import telemetry
from kshitij.kernel.config import GOOGLE_JWKS_URL, Settings
from kshitij.kernel.logs import CloudJsonFormatter, configure_logging
from tests.kernel.conftest import make_settings

TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
PARENT_SPAN = "00f067aa0ba902b7"


# --- configuration ------------------------------------------------------------------------


def test_issuer_and_audience_derive_from_the_project(keys: Path) -> None:
    settings = make_settings(keys)

    assert settings.issuer == "https://securetoken.google.com/test-project"
    assert settings.audience == "test-project"


def test_settings_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@h/d")
    monkeypatch.setenv("KSHITIJ_GCP_PROJECT", "from-env")
    monkeypatch.setenv("KSHITIJ_ENVIRONMENT", "prod")
    monkeypatch.setenv("KSHITIJ_LLM_PROVIDER", "vertex")
    monkeypatch.setenv("KSHITIJ_QUEUE_PROVIDER", "cloud_tasks")
    monkeypatch.setenv("KSHITIJ_WORKER_URL", "https://worker.example")
    monkeypatch.setenv("KSHITIJ_TASKS_SERVICE_ACCOUNT", "tasks@p.iam.gserviceaccount.com")
    monkeypatch.setenv("KSHITIJ_PAPERS_BUCKET", "kshitij-prod-papers")

    settings = Settings()  # type: ignore[call-arg]

    assert (settings.gcp_project, settings.environment) == ("from-env", "prod")
    assert settings.auth_jwks_url == GOOGLE_JWKS_URL


def test_unknown_kshitij_variables_are_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://u@h/d")
    monkeypatch.setenv("KSHITIJ_GCP_PROJECT", "p")
    monkeypatch.setenv("KSHITIJ_AUTH_DISABLED", "true")

    with pytest.raises(ValidationError, match="KSHITIJ_AUTH_DISABLED"):
        Settings()  # type: ignore[call-arg]


@pytest.mark.parametrize("environment", ["staging", "prod"])
@pytest.mark.parametrize(
    "override",
    [
        {"auth_jwks_url": "https://keys.example/jwks"},
        {"auth_jwks_file": "dev-keys/jwks.json"},
        {"auth_issuer": "https://evil.example"},
        {"auth_audience": "someone-else"},
    ],
)
def test_shared_environments_accept_only_google_tokens(
    environment: str, override: dict[str, str]
) -> None:
    with pytest.raises(ValidationError, match="Identity Platform tokens only"):
        Settings(
            environment=environment,  # type: ignore[arg-type]
            gcp_project="p",
            database_url="postgresql://u@h/d",
            **override,  # type: ignore[arg-type]
        )


def test_dev_may_use_local_keys(keys: Path) -> None:
    assert make_settings(keys).auth_jwks_file == keys / "jwks.json"


def test_key_urls_must_be_http(keys: Path) -> None:
    with pytest.raises(ValidationError, match="auth_jwks_url"):
        make_settings(keys, auth_jwks_url="file:///etc/jwks.json")


@pytest.mark.parametrize("url", ["mysql://u@h/d", "postgresql+psycopg://u@h/d", "h/d"])
def test_database_url_must_be_plain_postgres(keys: Path, url: str) -> None:
    with pytest.raises(ValidationError, match="database_url"):
        make_settings(keys, database_url=url)


# --- logs ------------------------------------------------------------------------------------


def log_record(message: str = "hello", exc: bool = False) -> logging.LogRecord:
    exc_info = None
    if exc:
        try:
            raise ValueError("kaput")
        except ValueError:
            import sys

            exc_info = sys.exc_info()
    return logging.LogRecord("kshitij.test", logging.WARNING, __file__, 1, message, (), exc_info)


def test_log_lines_are_cloud_logging_json() -> None:
    entry = json.loads(CloudJsonFormatter("proj").format(log_record()))

    assert entry["severity"] == "WARNING"
    assert entry["message"] == "hello"
    assert entry["logger"] == "kshitij.test"
    assert "trace_id" not in entry


def test_an_event_keeps_its_fields_as_numbers() -> None:
    record = log_record("budget")
    record.event = {"name": "budget", "percent": 80}
    entry = json.loads(CloudJsonFormatter("proj").format(record))
    assert entry["event"] == {"name": "budget", "percent": 80}


def test_log_lines_inside_a_span_carry_the_trace(provider: TracerProvider) -> None:
    with provider.get_tracer("test").start_as_current_span("work") as span:
        entry = json.loads(CloudJsonFormatter("proj").format(log_record(exc=True)))
        trace_id = format(span.get_span_context().trace_id, "032x")

    assert entry["trace_id"] == trace_id
    assert entry["logging.googleapis.com/trace"] == f"projects/proj/traces/{trace_id}"
    assert len(entry["logging.googleapis.com/spanId"]) == 16
    assert "ValueError: kaput" in entry["exception"]


def test_configure_logging_installs_exactly_one_json_handler(keys: Path) -> None:
    settings = make_settings(keys, log_level="DEBUG")
    configure_logging(settings)
    configure_logging(settings)

    root = logging.getLogger()
    ours = [h for h in root.handlers if isinstance(h.formatter, CloudJsonFormatter)]
    assert len(ours) == 1
    assert root.level == logging.DEBUG


# --- traces ----------------------------------------------------------------------------------


def test_incoming_trace_context_is_continued(
    client: TestClient, exporter: InMemorySpanExporter
) -> None:
    response = client.get(
        "/test/teapot", headers={"traceparent": f"00-{TRACE_ID}-{PARENT_SPAN}-01"}
    )

    version, trace_id, span_id, flags = response.headers["traceparent"].split("-")
    assert (version, trace_id, flags) == ("00", TRACE_ID, "01")
    server = [s for s in exporter.get_finished_spans() if s.kind.name == "SERVER"]
    assert len(server) == 1
    assert format(server[0].context.trace_id, "032x") == TRACE_ID
    assert server[0].parent is not None
    assert format(server[0].parent.span_id, "016x") == PARENT_SPAN
    assert format(server[0].context.span_id, "016x") == span_id


def test_a_request_without_context_starts_a_new_trace(client: TestClient) -> None:
    first = client.get("/test/teapot").headers["traceparent"].split("-")[1]
    second = client.get("/test/teapot").headers["traceparent"].split("-")[1]

    assert first != second
    assert first != "0" * 32


def test_probes_are_not_traced(client: TestClient, exporter: InMemorySpanExporter) -> None:
    response = client.get("/healthz")

    assert "traceparent" not in response.headers
    assert exporter.get_finished_spans() == ()


@pytest.mark.parametrize(("exporter_setting", "exported"), [("console", ["printed"]), ("none", [])])
def test_trace_exporter_setting(
    keys: Path, monkeypatch: pytest.MonkeyPatch, exporter_setting: str, exported: list[str]
) -> None:
    # ConsoleSpanExporter binds sys.stdout at import time, so record instead of capturing.
    recorder = InMemorySpanExporter()
    monkeypatch.setattr(telemetry, "ConsoleSpanExporter", lambda: recorder)
    provider = telemetry.tracer_provider(make_settings(keys, trace_exporter=exporter_setting))

    provider.get_tracer("test").start_span("printed").end()
    provider.force_flush()

    assert [span.name for span in recorder.get_finished_spans()] == exported


@pytest.mark.parametrize(
    ("amount", "text"),
    [
        ("0.00000060", "0.0000006"),
        ("0E-8", "0"),
        ("0.00002890", "0.0000289"),
        ("25", "25"),
        ("1E+1", "10"),
    ],
)
def test_money_is_written_in_plain_notation(amount: str, text: str) -> None:
    from decimal import Decimal

    from kshitij.kernel.models import StrictModel, Usd

    class Body(StrictModel):
        cost_usd: Usd

    assert Body(cost_usd=Decimal(amount)).model_dump(mode="json") == {"cost_usd": text}


def test_shared_environments_queue_on_cloud_tasks_with_a_worker() -> None:
    base = {"gcp_project": "p", "database_url": "postgresql://u@h/d", "llm_provider": "vertex"}

    with pytest.raises(ValidationError, match="must queue steps on Cloud Tasks"):
        Settings(environment="staging", **base)  # type: ignore[arg-type]
    with pytest.raises(ValidationError, match="KSHITIJ_WORKER_URL"):
        Settings(queue_provider="cloud_tasks", **base)  # type: ignore[arg-type]


def test_shared_environments_keep_papers_in_a_bucket() -> None:
    base = {
        "gcp_project": "p",
        "database_url": "postgresql://u@h/d",
        "llm_provider": "vertex",
        "queue_provider": "cloud_tasks",
        "worker_url": "https://w.example",
        "tasks_service_account": "t@p.iam.gserviceaccount.com",
    }
    with pytest.raises(ValidationError, match="KSHITIJ_PAPERS_BUCKET"):
        Settings(environment="staging", **base)  # type: ignore[arg-type]
    staging = Settings(environment="staging", papers_bucket="kshitij-staging-papers", **base)  # type: ignore[arg-type]
    assert staging.papers_bucket == "kshitij-staging-papers"


def test_cloud_trace_exports_to_the_settings_project(
    keys: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from opentelemetry.exporter import cloud_trace

    recorder = InMemorySpanExporter()
    projects: list[str] = []

    def fake(project_id: str) -> InMemorySpanExporter:
        projects.append(project_id)
        return recorder

    monkeypatch.setattr(cloud_trace, "CloudTraceSpanExporter", fake)
    provider = telemetry.tracer_provider(make_settings(keys, trace_exporter="cloud_trace"))
    provider.get_tracer("test").start_span("exported").end()
    provider.force_flush()

    assert projects == ["test-project"]
    assert [span.name for span in recorder.get_finished_spans()] == ["exported"]


def test_a_trace_the_edge_did_not_sample_is_still_recorded(keys: Path) -> None:
    from opentelemetry import context
    from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

    recorder = InMemorySpanExporter()
    provider = telemetry.tracer_provider(make_settings(keys))
    provider.add_span_processor(SimpleSpanProcessor(recorder))
    unsampled = {"traceparent": "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-00"}
    token = context.attach(TraceContextTextMapPropagator().extract(unsampled))
    try:
        provider.get_tracer("test").start_span("step").end()
    finally:
        context.detach(token)

    (span,) = recorder.get_finished_spans()
    assert format(span.context.trace_id, "032x") == "0af7651916cd43dd8448eb211c80319c"


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"service_accounts": '["tasks@p.iam.gserviceaccount.com"]'}, "needs KSHITIJ_SERVICE_AUD"),
        (
            {"service_accounts": '["not-an-email"]', "service_audience": "https://w.run.app"},
            "service account emails",
        ),
        ({"service_audience": "http://insecure"}, "should match pattern"),
    ],
)
def test_service_account_settings_are_checked(
    keys: Path, monkeypatch: pytest.MonkeyPatch, values: dict[str, str], message: str
) -> None:
    for name, value in values.items():
        monkeypatch.setenv(f"KSHITIJ_{name.upper()}", value)
    with pytest.raises(ValueError, match=message):
        make_settings(keys)
