from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from orbit.db.models import AllocationProposal, Campaign, Experiment, ExperimentAssignment
from orbit.experiments.cohort import as_utc, freeze_cohort
from orbit.experiments.contracts import SimulationInput
from orbit.experiments.ingestion import record_engagement
from orbit.experiments.measurement import finalize
from orbit.review.policy import canonical_hash
from orbit.review.service import ReviewBlocked, Snapshot


def unit_draw(salt: str, identity: str, purpose: str) -> float:
    return int(canonical_hash([salt, identity, purpose])[:13], 16) / (2**52)


def simulate(
    db: Session,
    campaign: Campaign,
    snapshot: Snapshot,
    configuration: SimulationInput,
) -> Experiment:
    baseline = db.scalar(
        select(Experiment)
        .join(
            AllocationProposal,
            Experiment.id == AllocationProposal.experiment_id,
        )
        .where(
            AllocationProposal.workspace_id == campaign.workspace_id,
            AllocationProposal.applied_version_id == snapshot.version.id,
            Experiment.workspace_id == campaign.workspace_id,
            Experiment.provenance == "simulated",
        )
    )
    if baseline is not None and baseline.configuration != configuration.model_dump(mode="json"):
        raise ReviewBlocked(
            "Use the same seed, cohort cap, and probabilities as the baseline simulation."
        )

    current = datetime.now(UTC)
    experiment = freeze_cohort(
        db, campaign, snapshot, "simulated", configuration=configuration, timestamp=current
    )
    if experiment.closed_at is not None:
        return experiment

    start, end = as_utc(experiment.starts_at), as_utc(experiment.ends_at)
    duration = end - start
    cohort = db.scalars(
        select(ExperimentAssignment).where(
            ExperimentAssignment.workspace_id == campaign.workspace_id,
            ExperimentAssignment.experiment_id == experiment.id,
        )
    ).all()
    for assignment in cohort:
        identity = str(assignment.contact_id)
        p = (
            configuration.probability_a
            if assignment.variant == "A"
            else configuration.probability_b
        )
        converted = unit_draw(experiment.salt, identity, "conversion") < p
        visited = converted or unit_draw(experiment.salt, identity, "visit") < 0.35
        stages = ["impression", "email_sent"]
        if visited:
            stages.extend(["clicked", "visited"])
        if converted:
            stages.append("converted")
        origin = unit_draw(experiment.salt, identity, "timing") * 0.75
        for index, kind in enumerate(stages):
            record_engagement(
                db,
                experiment,
                assignment,
                kind=kind,
                source_key=f"sim:{assignment.id}:{kind}",
                occurred_at=start + duration * (origin + 0.035 * index),
            )
    finalize(db, experiment, timestamp=current)
    return experiment
