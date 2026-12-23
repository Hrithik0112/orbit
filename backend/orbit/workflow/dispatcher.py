"""PostgreSQL outbox dispatcher and expired-lease sweeper."""

import logging
from collections.abc import Callable
from datetime import timedelta
from time import sleep
from uuid import UUID

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from orbit.config import get_settings
from orbit.db.models import LaunchRequest, WorkflowOutbox, WorkflowRun, WorkflowStep
from orbit.db.session import engine_for
from orbit.telemetry import configure, span
from orbit.workflow.engine import recover_expired, step_and_run
from orbit.workflow.state import now

logger = logging.getLogger(__name__)


def dispatch_one(db: Session, publish: Callable[[UUID], None]) -> bool:
    item = db.scalar(
        select(WorkflowOutbox)
        .where(
            WorkflowOutbox.available_at <= now(),
        )
        .order_by(WorkflowOutbox.available_at, WorkflowOutbox.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if item is None:
        return False
    item.publish_attempts += 1
    traceparent = db.scalar(
        select(LaunchRequest.traceparent)
        .join(
            WorkflowRun,
            WorkflowRun.launch_id == LaunchRequest.id,
        )
        .join(WorkflowStep, WorkflowStep.run_id == WorkflowRun.id)
        .where(WorkflowStep.id == item.step_id)
    )
    try:
        with span(
            "orbit.outbox.dispatch", parent={"traceparent": traceparent} if traceparent else {}
        ):
            publish(item.step_id)
    except Exception as exc:
        item.available_at = now() + timedelta(seconds=min(30, 2 ** min(item.publish_attempts, 5)))
        logger.warning("Workflow signal %s was deferred (%s)", item.id, type(exc).__name__)
    else:
        # Retain the signal until the worker claims it. A lost Redis delivery can be republished.
        item.last_published_at = now()
        item.available_at = now() + timedelta(seconds=15)
    return True


def sweep(engine: Engine) -> None:
    with Session(engine) as db:
        ids = list(
            db.scalars(
                select(WorkflowStep.id)
                .where(
                    WorkflowStep.status == "RUNNING",
                    WorkflowStep.lease_until <= now(),
                )
                .order_by(WorkflowStep.lease_until)
                .limit(20)
            )
        )
    for step_id in ids:
        with Session(engine) as db:
            loaded = step_and_run(db, step_id)
            if loaded is not None:
                recover_expired(db, *loaded)
                db.commit()


def main() -> None:
    from orbit.workers.app import publish_workflow_step
    from orbit.workflow.sqs import publish_sqs_step

    configure("dispatcher")
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    engine = engine_for(settings.database_url)
    publish = publish_sqs_step if settings.workflow_transport == "sqs" else publish_workflow_step
    while True:
        try:
            sweep(engine)
            for _ in range(20):
                with Session(engine) as db:
                    if not dispatch_one(db, publish):
                        break
                    db.commit()
        except Exception as exc:
            logger.warning("Workflow dispatcher will retry (%s)", type(exc).__name__)
        sleep(1)


if __name__ == "__main__":
    main()
