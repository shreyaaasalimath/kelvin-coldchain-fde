"""OpenTelemetry tracing. Exports OTLP when KELVIN_OTEL_EXPORTER_ENDPOINT is set; otherwise spans are
still created (trace ids appear in logs) but not exported."""
from __future__ import annotations

from opentelemetry import trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider

from kelvin.config import get_settings


def setup_tracing(app) -> None:
    provider = TracerProvider(resource=Resource.create({"service.name": "kelvin-api"}))
    ep = get_settings().otel_exporter_endpoint
    if ep:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=ep)))
    trace.set_tracer_provider(provider)
    FastAPIInstrumentor.instrument_app(app, excluded_urls="health/.*,metrics")


tracer = trace.get_tracer("kelvin")
