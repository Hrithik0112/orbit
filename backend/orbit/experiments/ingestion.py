from datetime import datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from orbit.db.models import (
    EngagementEvent,
    Experiment,
    ExperimentAssignment,
    ExperimentRun,
    RunRecipient,
    WorkflowRun,
)
from orbit.experiments.cohort import as_utc

WORKFLOW_KINDS = {
    "email.test_sent": "email_sent",
    "ad.simulated_impression": "impression",
    "landing.clicked": "clicked",
    "landing.visited": "visited",
    "lead.test_converted": "converted",
}


def record_engagement(
    db: Session,
    experiment: Experiment,
    assignment: ExperimentAssignment,
    *,
    kind: str,
    source_key: str,
    occurred_at: datetime,
    run: WorkflowRun | None = None,
) -> bool:
    """Admit one correlated contact event of each type inside the fixed attribution window."""
    if (
        occurred_at.tzinfo is None
        or not source_key
        or len(source_key) > 250
        or kind not in WORKFLOW_KINDS.values()
        or experiment.closed_at is not None
        or not as_utc(experiment.starts_at) <= occurred_at < as_utc(experiment.ends_at)
        or assignment.workspace_id != experiment.workspace_id
        or assignment.experiment_id != experiment.id
        or (experiment.provenance == "observed_local") != (run is not None)
        or (
            run is not None
            and (
                run.workspace_id != experiment.workspace_id
                or run.campaign_version_id != experiment.campaign_version_id
            )
        )
    ):
        return False
    existing = db.scalar(
        select(EngagementEvent.id)
        .where(
            EngagementEvent.experiment_id == experiment.id,
            EngagementEvent.workspace_id == experiment.workspace_id,
            or_(
                EngagementEvent.source_key == source_key,
                (EngagementEvent.assignment_id == assignment.id) & (EngagementEvent.kind == kind),
            ),
        )
        .limit(1)
    )
    if existing is not None:
        return False
    db.add(
        EngagementEvent(
            workspace_id=experiment.workspace_id,
            experiment_id=experiment.id,
            assignment_id=assignment.id,
            run_id=run.id if run else None,
            kind=kind,
            source_key=source_key,
            occurred_at=occurred_at,
        )
    )
    return True


def ingest_workflow_event(
    db: Session,
    run: WorkflowRun,
    recipient: RunRecipient,
    event_kind: str,
    sequence: int,
    occurred_at: datetime,
) -> None:
    kind = WORKFLOW_KINDS.get(event_kind)
    if kind is None or recipient.run_id != run.id or recipient.workspace_id != run.workspace_id:
        return
    experiment = db.scalar(
        select(Experiment)
        .join(
            ExperimentRun,
            ExperimentRun.experiment_id == Experiment.id,
        )
        .where(
            ExperimentRun.run_id == run.id,
            ExperimentRun.workspace_id == run.workspace_id,
            Experiment.workspace_id == run.workspace_id,
            Experiment.provenance == "observed_local",
        )
    )
    if experiment is None:
        return
    assignment = db.scalar(
        select(ExperimentAssignment).where(
            ExperimentAssignment.experiment_id == experiment.id,
            ExperimentAssignment.workspace_id == run.workspace_id,
            ExperimentAssignment.contact_id == recipient.contact_id,
            ExperimentAssignment.variant == recipient.variant,
            ExperimentAssignment.persona_id == recipient.persona_id,
        )
    )
    if assignment is not None:
        record_engagement(
            db,
            experiment,
            assignment,
            kind=kind,
            source_key=f"workflow:{run.id}:{sequence}",
            occurred_at=occurred_at,
            run=run,
        )
