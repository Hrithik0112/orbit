from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from orbit.config import Settings
from orbit.db.models import (
    Campaign,
    ExperimentAssignment,
    ExperimentRun,
    LaunchRequest,
    RunRecipient,
    WorkflowRun,
    WorkflowStep,
    WorkflowVersion,
)
from orbit.experiments.cohort import freeze_cohort
from orbit.review.policy import canonical_hash
from orbit.review.service import ReviewBlocked, Snapshot
from orbit.workflow.graph import Graph, local_trial
from orbit.workflow.publication import current_graph
from orbit.workflow.state import TERMINAL, event, now, schedule, step_for


def make_run(
    db: Session,
    campaign: Campaign,
    launch: LaunchRequest,
    snapshot: Snapshot,
    settings: Settings,
) -> WorkflowRun:
    """Join launch, immutable assets, run state, and the first outbox event in one transaction."""
    existing = db.scalar(
        select(WorkflowRun).where(
            WorkflowRun.workspace_id == campaign.workspace_id,
            WorkflowRun.launch_id == launch.id,
        )
    )
    if existing:
        return existing
    if db.scalar(
        select(WorkflowRun.id)
        .where(
            WorkflowRun.workspace_id == campaign.workspace_id,
            WorkflowRun.campaign_id == campaign.id,
            WorkflowRun.status.not_in(TERMINAL),
        )
        .limit(1)
    ):
        raise ReviewBlocked("This campaign already has a run in progress.")

    by_arm = {
        (entry["persona_id"], entry["variant"], entry["channel"]): UUID(entry["asset_version_id"])
        for entry in snapshot.asset_manifest
    }
    experiment = freeze_cohort(db, campaign, snapshot, "observed_local")
    cohort = db.scalars(
        select(ExperimentAssignment)
        .where(
            ExperimentAssignment.workspace_id == campaign.workspace_id,
            ExperimentAssignment.experiment_id == experiment.id,
        )
        .order_by(ExperimentAssignment.contact_id)
    ).all()

    published = current_graph(db, campaign.workspace_id, campaign.id)
    if published is not None:
        workflow = published[1]
        graph = Graph.model_validate(workflow.graph)
    else:
        graph = local_trial(settings.workflow_wait_seconds, settings.workflow_conversion_seconds)
        encoded = graph.model_dump(mode="json")
        workflow = WorkflowVersion(
            workspace_id=campaign.workspace_id,
            name=graph.version,
            graph=encoded,
            graph_hash=canonical_hash(encoded),
        )
        db.add(workflow)
        db.flush()
    run = WorkflowRun(
        workspace_id=campaign.workspace_id,
        campaign_id=campaign.id,
        campaign_version_id=snapshot.version.id,
        launch_id=launch.id,
        workflow_version_id=workflow.id,
        status="QUEUED",
        event_cursor=0,
    )
    db.add(run)
    db.flush()
    for node in graph.nodes:
        db.add(
            WorkflowStep(
                workspace_id=run.workspace_id,
                run_id=run.id,
                node_key=node.key,
                status="PENDING",
            )
        )
    db.add(ExperimentRun(workspace_id=run.workspace_id, experiment_id=experiment.id, run_id=run.id))
    for assignment in cohort:
        persona_id, variant = assignment.persona_id, assignment.variant
        db.add(
            RunRecipient(
                workspace_id=run.workspace_id,
                run_id=run.id,
                contact_id=assignment.contact_id,
                persona_id=persona_id,
                variant=variant,
                landing_published=False,
                email_version_id=by_arm[(str(persona_id), variant, "email")],
                landing_version_id=by_arm[(str(persona_id), variant, "landing")],
                ad_version_id=by_arm[(str(persona_id), variant, "ad")],
            )
        )
    db.flush()
    campaign.status = "ACTIVE"
    event(db, run, "run.queued", f"Queued a local simulation for {len(cohort)} synthetic contacts.")
    schedule(db, run, step_for(db, run, graph.entry), when=now())
    return run
