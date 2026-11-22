"""OpenTelemetry tracing for HTTP and database calls (baseline §10).

Export to Cloud Trace is wired at B09, where it can be verified against the real backend;
until then spans go nowhere, or to the console when KSHITIJ_TRACE_EXPORTER=console.
"""

from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.psycopg import PsycopgInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter

from kshitij.kernel.config import Settings

# Probes are called every few seconds and say nothing about user requests.
UNTRACED = "healthz,readyz"


def tracer_provider(settings: Settings) -> TracerProvider:
    resource = Resource.create(
        {"service.name": settings.service_name, "deployment.environment": settings.environment}
    )
    provider = TracerProvider(resource=resource)
    if settings.trace_exporter == "console":
        provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))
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
