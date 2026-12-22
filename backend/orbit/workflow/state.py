from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from orbit.db.models import (
    Campaign,
    RunRecipient,
    WorkflowEvent,
    WorkflowOutbox,
    WorkflowRun,
    WorkflowStep,
    WorkflowVersion,
)
from orbit.experiments.ingestion import ingest_workflow_event
from orbit.review.policy import canonical_hash
from orbit.workflow.graph import Graph, Node

TERMINAL = {"SUCCEEDED", "FAILED", "CANCELLED"}
STOPPED = TERMINAL | {"PAUSED", "REVIEW_REQUIRED"}
DUE = {"PENDING", "WAITING", "RETRY_WAIT"}


def now() -> datetime:
    return datetime.now(UTC)


def utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def graph_for(db: Session, run: WorkflowRun) -> Graph:
    row = db.scalar(
        select(WorkflowVersion).where(
            WorkflowVersion.id == run.workflow_version_id,
            WorkflowVersion.workspace_id == run.workspace_id,
        )
    )
    if row is None or canonical_hash(row.graph) != row.graph_hash:
        raise ValueError("The workflow graph does not match its saved version.")
    return Graph.model_validate(row.graph)


def step_for(db: Session, run: WorkflowRun, key: str) -> WorkflowStep:
    return db.scalars(
        select(WorkflowStep).where(
            WorkflowStep.run_id == run.id,
            WorkflowStep.workspace_id == run.workspace_id,
            WorkflowStep.node_key == key,
        )
    ).one()


def run_recipients(db: Session, run: WorkflowRun) -> list[RunRecipient]:
    return list(
        db.scalars(
            select(RunRecipient)
            .where(
                RunRecipient.run_id == run.id,
                RunRecipient.workspace_id == run.workspace_id,
            )
            .order_by(RunRecipient.contact_id)
        )
    )


def notify(db: Session, step: WorkflowStep, when: datetime | None) -> None:
    item = db.scalar(
        select(WorkflowOutbox)
        .where(
            WorkflowOutbox.step_id == step.id,
            WorkflowOutbox.workspace_id == step.workspace_id,
        )
        .with_for_update()
    )
    if item is None:
        if when is not None:
            db.add(
                WorkflowOutbox(
                    workspace_id=step.workspace_id,
                    step_id=step.id,
                    available_at=when,
                    publish_attempts=0,
                )
            )
    else:
        item.available_at = when
        item.publish_attempts = 0


def schedule(
    db: Session,
    run: WorkflowRun,
    step: WorkflowStep,
    *,
    when: datetime,
    status: str = "PENDING",
) -> None:
    step.status = status
    step.due_at = when
    step.lease_until = None
    step.lease_id = None
    notify(db, step, when if run.status not in STOPPED else None)


def event(
    db: Session,
    run: WorkflowRun,
    kind: str,
    detail: str,
    *,
    step: WorkflowStep | None = None,
    recipient: RunRecipient | None = None,
    source_key: str | None = None,
) -> None:
    # Callers hold the run lock. Unique sequence and source keys back the replay cursor.
    run.event_cursor += 1
    recorded_at = now()
    db.add(
        WorkflowEvent(
            workspace_id=run.workspace_id,
            run_id=run.id,
            sequence=run.event_cursor,
            kind=kind,
            detail=detail,
            step_key=step.node_key if step else None,
            recipient_id=recipient.id if recipient else None,
            source_key=source_key,
            created_at=recorded_at,
        )
    )
    if recipient is not None:
        ingest_workflow_event(db, run, recipient, kind, run.event_cursor, recorded_at)


def complete(
    db: Session,
    run: WorkflowRun,
    step: WorkflowStep,
    node: Node,
    *,
    branch: bool = True,
    detail: str = "Step completed.",
) -> None:
    step.status = "SUCCEEDED"
    step.due_at = step.lease_until = None
    step.lease_id = None
    step.error = None
    event(db, run, "step.completed", detail, step=step)
    target = node.next if branch else node.otherwise
    if target is not None:
        schedule(db, run, step_for(db, run, target), when=now())


def transition_terminal(
    db: Session,
    campaign: Campaign,
    run: WorkflowRun,
    status: str,
    message: str,
) -> None:
    run.status = status
    run.error = message if status == "FAILED" else None
    run.previous_status = None
    campaign.status = {"SUCCEEDED": "COMPLETED", "FAILED": "FAILED", "CANCELLED": "CANCELLED"}[
        status
    ]
    event(db, run, f"run.{status.lower()}", message)


def action_key(run: WorkflowRun, step: WorkflowStep, recipient_id: UUID) -> str:
    return "/".join(
        map(
            str,
            (
                run.workspace_id,
                run.id,
                step.node_key,
                recipient_id,
                run.campaign_version_id,
            ),
        )
    )
