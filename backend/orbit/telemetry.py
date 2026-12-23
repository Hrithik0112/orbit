"""Optional local OTLP telemetry. Never record request bodies, addresses or model text."""

import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager

from opentelemetry import metrics, trace
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Span, SpanKind
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

tracer = trace.get_tracer("orbit")
meter = metrics.get_meter("orbit")
propagator = TraceContextTextMapPropagator()
api_count = meter.create_counter("orbit_api_requests")
api_duration = meter.create_histogram("orbit_api_request_duration", unit="s")
queue_count = meter.create_counter("orbit_queue_publish")
task_count = meter.create_counter("orbit_worker_tasks")
task_duration = meter.create_histogram("orbit_worker_task_duration", unit="s")
model_count = meter.create_counter("orbit_model_calls")
model_duration = meter.create_histogram("orbit_model_latency", unit="s")
experiment_rate = meter.create_histogram("orbit_experiment_signup_rate", unit="1")
_configured = False


def configure(service: str) -> None:
    global _configured
    if _configured or os.getenv("ORBIT_TELEMETRY") != "1":
        return
    resource = Resource.create({"service.name": f"orbit-{service}"})
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    metrics.set_meter_provider(
        MeterProvider(
            resource=resource,
            metric_readers=[
                PeriodicExportingMetricReader(
                    OTLPMetricExporter(),
                    export_interval_millis=3000,
                )
            ],
        )
    )
    _configured = True


def carrier() -> dict[str, str]:
    headers: dict[str, str] = {}
    propagator.inject(headers)
    # A local trace parent is enough. Do not carry external baggage or tracestate.
    return {"traceparent": headers["traceparent"]} if "traceparent" in headers else {}


@contextmanager
def span(
    name: str,
    *,
    parent: Mapping[str, str] | None = None,
    kind: SpanKind = SpanKind.INTERNAL,
) -> Iterator[Span]:
    context: Context | None = propagator.extract(parent) if parent is not None else None
    # Standard exception recording includes arbitrary exception strings and stack traces.
    with tracer.start_as_current_span(
        name,
        context=context,
        kind=kind,
        record_exception=False,
        set_status_on_exception=False,
    ) as current:
        yield current
