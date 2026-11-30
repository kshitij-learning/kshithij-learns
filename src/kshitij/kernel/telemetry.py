"""OpenTelemetry tracing for HTTP and database calls (baseline §10).

Spans go to Cloud Trace when KSHITIJ_TRACE_EXPORTER=cloud_trace (B09), to the console with
`console`, and nowhere by default. A request arriving with a W3C traceparent (from a client, or
from Cloud Tasks carrying the API's trace to the worker) continues that trace. It is recorded
even when the caller's edge chose not to sample it: Cloud Run's front end samples few
requests, and a pipeline step's trace is only useful whole.
"""

from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter, SpanExporter
from opentelemetry.sdk.trace.sampling import ALWAYS_ON, ParentBased

from kshitij.kernel.config import Settings

# Probes are called every few seconds and say nothing about user requests.
UNTRACED = "healthz,readyz"


def tracer_provider(settings: Settings) -> TracerProvider:
    resource = Resource.create(
        {"service.name": settings.service_name, "deployment.environment": settings.environment}
    )
    provider = TracerProvider(
        resource=resource, sampler=ParentBased(ALWAYS_ON, remote_parent_not_sampled=ALWAYS_ON)
    )
    exporter: SpanExporter | None = None
    if settings.trace_exporter == "console":
        exporter = ConsoleSpanExporter()
    elif settings.trace_exporter == "cloud_trace":
        from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter

        exporter = CloudTraceSpanExporter(project_id=settings.gcp_project)  # type: ignore[no-untyped-call]
    if exporter is not None:
        provider.add_span_processor(BatchSpanProcessor(exporter))
    return provider


async def _traceparent_out(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Return the server span's W3C traceparent, so a client can quote it in a bug report."""
    response = await call_next(request)
    context = trace.get_current_span().get_span_context()
    if context.is_valid:
        response.headers["traceparent"] = (
            f"00-{context.trace_id:032x}-{context.span_id:016x}-{context.trace_flags:02x}"
        )
    return response


def instrument(app: FastAPI, provider: TracerProvider) -> None:
    # Added before the OpenTelemetry middleware, so it runs inside the server span.
    app.middleware("http")(_traceparent_out)
    FastAPIInstrumentor.instrument_app(app, tracer_provider=provider, excluded_urls=UNTRACED)
    # Patches psycopg process-wide; the first provider wins, which is one per process in practice.
    instrumentor = PsycopgInstrumentor()
    if not instrumentor.is_instrumented_by_opentelemetry:
        instrumentor.instrument(tracer_provider=provider)
