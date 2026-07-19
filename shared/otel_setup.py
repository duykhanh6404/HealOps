"""
Shared OpenTelemetry helper for HealOps demo services.
"""

import os
import logging

from opentelemetry import trace, metrics
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource, SERVICE_NAME
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor

logger = logging.getLogger(__name__)


def setup_otel(service_name: str, app=None):
    """Initialize OTel tracing + metrics → Grafana LGTM (OTLP/HTTP)."""
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4318")

    resource = Resource.create({
        SERVICE_NAME: service_name,
        "deployment.environment": os.getenv("DEPLOYMENT_ENV", "demo"),
        "service.namespace": "healops",
        "healops.domain": "clinical_care",
    })

    tracer_provider = TracerProvider(resource=resource)
    span_exporter = OTLPSpanExporter(endpoint=f"{endpoint}/v1/traces")
    tracer_provider.add_span_processor(BatchSpanProcessor(span_exporter))
    trace.set_tracer_provider(tracer_provider)

    metric_exporter = OTLPMetricExporter(endpoint=f"{endpoint}/v1/metrics")
    interval = int(os.getenv("OTEL_METRIC_EXPORT_INTERVAL", "5000"))
    metric_reader = PeriodicExportingMetricReader(
        metric_exporter, export_interval_millis=interval
    )
    meter_provider = MeterProvider(resource=resource, metric_readers=[metric_reader])
    metrics.set_meter_provider(meter_provider)

    RequestsInstrumentor().instrument()
    if app is not None:
        FastAPIInstrumentor.instrument_app(app)

    logger.info(f"[OTel] {service_name} → {endpoint}")
    return trace.get_tracer(service_name), metrics.get_meter(service_name)
