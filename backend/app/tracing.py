"""OpenTelemetry tracing, exported to any OTLP backend and/or Langfuse.

Spans follow the OpenTelemetry GenAI semantic conventions (``gen_ai.*``):
``invoke_agent`` for a whole agent run, ``chat`` for each model turn (model,
finish reason, token usage) and ``execute_tool`` for each tool call, plus
retrieval spans. One tracer provider feeds two optional destinations:

* OTLP over HTTP (``TRACING_ENABLED=true``): Jaeger in docker compose, or any
  collector set with the standard ``OTEL_EXPORTER_OTLP_*`` variables;
* Langfuse (``LANGFUSE_PUBLIC_KEY`` + ``LANGFUSE_SECRET_KEY``): the Langfuse SDK
  adds its span processor to this provider, so the same spans arrive as Langfuse
  traces with generations, tools and token usage. ``langfuse.*`` attributes on
  the spans set trace names, inputs and outputs for the Langfuse UI. The eval
  harness uses the same client to record experiments and scores
  (``evals/langfuse_export.py``).
"""

from __future__ import annotations

import logging
import os
from typing import TYPE_CHECKING

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter, SpanExporter

from app.config import Settings

if TYPE_CHECKING:
    from langfuse import Langfuse

log = logging.getLogger(__name__)

TRACER_NAME = "support-agent-lab"
tracer = trace.get_tracer(TRACER_NAME)

_configured = False
_provider: TracerProvider | None = None
_langfuse: Langfuse | None = None


def _export_to_langfuse(span: ReadableSpan) -> bool:
    """Send this service's spans plus whatever Langfuse exports by default (its own and GenAI spans)."""
    from langfuse import is_default_export_span

    scope = span.instrumentation_scope
    return (scope is not None and scope.name == TRACER_NAME) or is_default_export_span(span)


def configure_tracing(settings: Settings, exporter: SpanExporter | None = None) -> TracerProvider | None:
    """Register a global tracer provider. Safe to call more than once."""
    global _configured, _provider, _langfuse
    use_langfuse = exporter is None and settings.langfuse_enabled
    if _configured or not (settings.tracing_enabled or exporter is not None or use_langfuse):
        return None
    provider = TracerProvider(
        resource=Resource.create(
            {
                "service.name": os.environ.get("OTEL_SERVICE_NAME") or settings.service_name,
                "deployment.environment": settings.environment,
            }
        )
    )
    if exporter is not None:
        from opentelemetry.sdk.trace.export import SimpleSpanProcessor

        provider.add_span_processor(SimpleSpanProcessor(exporter))
    elif settings.tracing_enabled:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        if settings.tracing_console:
            provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))
    trace.set_tracer_provider(provider)
    if use_langfuse:
        from langfuse import Langfuse

        assert settings.langfuse_secret_key is not None
        _langfuse = Langfuse(
            public_key=settings.langfuse_public_key,
            secret_key=settings.langfuse_secret_key.get_secret_value(),
            base_url=settings.langfuse_base_url,
            environment=settings.environment,
            tracer_provider=provider,
            should_export_span=_export_to_langfuse,
        )
        log.info("Langfuse export enabled: %s", settings.langfuse_base_url)
    _provider = provider
    _configured = True
    log.info("OpenTelemetry tracing enabled")
    return provider


def get_langfuse() -> Langfuse | None:
    """The Langfuse client, when tracing was configured with Langfuse keys."""
    return _langfuse


def flush_tracing() -> None:
    """Export buffered spans and Langfuse events now (short-lived processes such as the eval run)."""
    if _provider is not None:
        _provider.force_flush()
    if _langfuse is not None:
        _langfuse.flush()


def current_trace_id() -> str:
    ctx = trace.get_current_span().get_span_context()
    return format(ctx.trace_id, "032x") if ctx.is_valid else ""
