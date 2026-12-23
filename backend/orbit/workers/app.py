from collections.abc import Callable
from time import monotonic
from typing import Any
from uuid import UUID

from celery import Celery
from celery.signals import worker_process_init
from opentelemetry.trace import SpanKind

from orbit.agents.jobs import execute_generation
from orbit.config import get_settings
from orbit.telemetry import carrier, configure, queue_count, span, task_count, task_duration
from orbit.workflow.engine import execute_step

settings = get_settings()
celery_app = Celery("orbit", broker=settings.redis_url)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    enable_utc=True,
    timezone="UTC",
    broker_connection_retry_on_startup=True,
    worker_prefetch_multiplier=1,
    broker_connection_timeout=3,
    broker_transport_options={"socket_connect_timeout": 3, "socket_timeout": 3},
)


@worker_process_init.connect  # type: ignore[untyped-decorator]
def configure_worker(**_: object) -> None:
    configure("worker")


@celery_app.task(name="orbit.ping")  # type: ignore[untyped-decorator]
def ping() -> str:
    return "pong"


def execute(task: Any, name: str, operation: Callable[[], None]) -> None:
    inbound = task.request.headers or {}
    parent = inbound.get("traceparent")
    started = monotonic()
    outcome = "completed"
    with span(
        "orbit.worker.execute",
        parent={"traceparent": parent} if isinstance(parent, str) else {},
        kind=SpanKind.CONSUMER,
    ) as current:
        try:
            operation()
        except Exception:
            outcome = "error"
            raise
        finally:
            labels = {"task": name, "outcome": outcome}
            current.set_attributes(labels)
            task_count.add(1, labels)
            task_duration.record(monotonic() - started, labels)


def publish(name: str, args: list[str], **options: Any) -> None:
    outcome = "sent"
    with span("orbit.queue.publish", kind=SpanKind.PRODUCER) as current:
        try:
            celery_app.send_task(name, args=args, headers=carrier(), retry=False, **options)
        except Exception:
            outcome = "error"
            raise
        finally:
            labels = {"task": name, "outcome": outcome}
            current.set_attributes(labels)
            queue_count.add(1, labels)


@celery_app.task(  # type: ignore[untyped-decorator]
    name="orbit.generate_campaign",
    bind=True,
    acks_late=True,
    reject_on_worker_lost=True,
    time_limit=175,
)
def generate_campaign(task: Any, job_id: str, workspace_id: str) -> None:
    execute(task, "generate", lambda: execute_generation(UUID(job_id), UUID(workspace_id)))


def publish_generation(job_id: UUID, workspace_id: UUID) -> None:
    publish("orbit.generate_campaign", [str(job_id), str(workspace_id)], expires=120)


@celery_app.task(  # type: ignore[untyped-decorator]
    name="orbit.workflow_step",
    bind=True,
    acks_late=True,
    reject_on_worker_lost=True,
    time_limit=35,
)
def workflow_step(task: Any, step_id: str) -> None:
    execute(task, "workflow_step", lambda: execute_step(UUID(step_id)))


def publish_workflow_step(step_id: UUID) -> None:
    publish("orbit.workflow_step", [str(step_id)])
