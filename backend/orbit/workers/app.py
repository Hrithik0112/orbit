from uuid import UUID

from celery import Celery

from orbit.agents.jobs import execute_generation
from orbit.config import get_settings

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


@celery_app.task(name="orbit.ping")  # type: ignore[untyped-decorator]
def ping() -> str:
    return "pong"


@celery_app.task(  # type: ignore[untyped-decorator]
    name="orbit.generate_campaign",
    acks_late=True,
    reject_on_worker_lost=True,
    time_limit=175,
)
def generate_campaign(job_id: str, workspace_id: str) -> None:
    execute_generation(UUID(job_id), UUID(workspace_id))


def publish_generation(job_id: UUID, workspace_id: UUID) -> None:
    celery_app.send_task(
        "orbit.generate_campaign",
        args=[str(job_id), str(workspace_id)],
        retry=False,
        expires=120,
    )
