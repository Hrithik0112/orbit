from celery import Celery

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
)


@celery_app.task(name="orbit.ping")  # type: ignore[untyped-decorator]
def ping() -> str:
    return "pong"
