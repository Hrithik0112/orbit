from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from orbit.telemetry import carrier, span
from orbit.workers import app


def test_generation_and_outbox_publish_propagate_traceparent(monkeypatch):
    requests = []
    monkeypatch.setattr(
        app.celery_app, "send_task", lambda *args, **kwargs: requests.append(kwargs)
    )
    provider = TracerProvider()
    tracer = provider.get_tracer("test")
    with tracer.start_as_current_span("request") as current:
        original = carrier()
        trace_id = trace.format_trace_id(current.get_span_context().trace_id)
    with span("dispatch", parent=original):
        app.publish("orbit.workflow_step", ["step-id"])
    header = requests[0]["headers"]
    assert set(header) == {"traceparent"}
    assert trace_id in header["traceparent"]
    provider.shutdown()
