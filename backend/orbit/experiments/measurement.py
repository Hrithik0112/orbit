from collections import Counter
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from orbit.agents.contracts import Arm
from orbit.db.models import (
    AllocationProposal,
    CampaignInsight,
    EngagementEvent,
    Experiment,
    ExperimentAssignment,
)
from orbit.experiments.cohort import as_utc
from orbit.experiments.contracts import Allocation, ArmMetrics, Metrics, SimulationInput
from orbit.experiments.statistics import compare
from orbit.review.service import ReviewBlocked
from orbit.telemetry import experiment_rate


def metrics(
    db: Session,
    experiment: Experiment,
    *,
    segment: str | None = None,
    variant: Arm | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> Metrics:
    exploratory = any(v is not None for v in (segment, variant, since, until))
    if experiment.final_summary is not None and not exploratory:
        return Metrics.model_validate(experiment.final_summary)

    cohort_filters = [
        ExperimentAssignment.experiment_id == experiment.id,
        ExperimentAssignment.workspace_id == experiment.workspace_id,
    ]
    if segment is not None:
        cohort_filters.append(ExperimentAssignment.segment == segment)
    if variant is not None:
        cohort_filters.append(ExperimentAssignment.variant == variant)
    groups = db.execute(
        select(
            ExperimentAssignment.persona_id,
            ExperimentAssignment.variant,
            func.count(),
        )
        .where(*cohort_filters)
        .group_by(
            ExperimentAssignment.persona_id,
            ExperimentAssignment.variant,
        )
    ).all()
    assigned = {(persona, arm): count for persona, arm, count in groups}
    start = max(as_utc(experiment.starts_at), as_utc(since)) if since else experiment.starts_at
    stop = min(as_utc(experiment.ends_at), as_utc(until)) if until else experiment.ends_at
    aggregates = db.execute(
        select(
            ExperimentAssignment.persona_id,
            ExperimentAssignment.variant,
            EngagementEvent.kind,
            func.count(),
        )
        .join(EngagementEvent, EngagementEvent.assignment_id == ExperimentAssignment.id)
        .where(
            *cohort_filters,
            EngagementEvent.experiment_id == experiment.id,
            EngagementEvent.workspace_id == experiment.workspace_id,
            EngagementEvent.occurred_at >= start,
            EngagementEvent.occurred_at < stop,
        )
        .group_by(
            ExperimentAssignment.persona_id,
            ExperimentAssignment.variant,
            EngagementEvent.kind,
        )
    ).all()
    totals: Counter[tuple[str, str]] = Counter()
    impressions: dict[tuple[UUID, str], int] = {}
    for persona, arm, kind, count in aggregates:
        totals[arm, kind] += count
        if kind == "impression":
            impressions[persona, arm] = count

    a: Arm = "A"
    b: Arm = "B"
    arms = []
    for arm in (a, b):
        enrollment = sum(count for (_, key), count in assigned.items() if key == arm)
        converted = totals[arm, "converted"]
        allocations = [Allocation.model_validate(row) for row in experiment.allocations]
        budget = [
            row
            for row in allocations
            if row.variant == arm
            and (segment is None or row.segment == segment)
            and (variant is None or arm == variant)
        ]
        spend = sum(
            row.budget_cents * min(impressions.get((row.persona_id, arm), 0), n) // n
            for row in budget
            if (n := assigned.get((row.persona_id, arm), 0))
        )
        arms.append(
            ArmMetrics(
                variant=arm,
                assigned=enrollment,
                simulated_impressions=totals[arm, "impression"],
                emails=totals[arm, "email_sent"],
                clicked=totals[arm, "clicked"],
                visited=totals[arm, "visited"],
                converted=converted,
                conversion_rate=converted / enrollment if enrollment else None,
                simulated_spend_cents=spend,
                allocation_cents=sum(row.budget_cents for row in budget),
            )
        )
    closed = experiment.closed_at is not None
    return Metrics.model_validate(
        {
            "experiment_id": experiment.id,
            "provenance": experiment.provenance,
            "metric": experiment.metric,
            "hypothesis": experiment.hypothesis,
            "starts_at": as_utc(experiment.starts_at),
            "ends_at": as_utc(experiment.ends_at),
            "closed": closed,
            "min_per_arm": experiment.min_per_arm,
            "arms": arms,
            "comparison": compare(
                arms[0],
                arms[1],
                closed=closed,
                minimum=experiment.min_per_arm,
                exploratory=exploratory,
            ),
            "configuration": SimulationInput.model_validate(experiment.configuration)
            if experiment.provenance == "simulated"
            else None,
        }
    )


def finalize(db: Session, experiment: Experiment, *, timestamp: datetime | None = None) -> Metrics:
    if experiment.final_summary is not None:
        return Metrics.model_validate(experiment.final_summary)
    current = timestamp or datetime.now(UTC)
    if current < as_utc(experiment.ends_at):
        raise ReviewBlocked("The fixed attribution window is still open.")
    experiment.closed_at = current
    summary = metrics(db, experiment)
    experiment.final_summary = summary.model_dump(mode="json")
    for arm in summary.arms:
        if arm.conversion_rate is not None:
            experiment_rate.record(
                arm.conversion_rate, {"provenance": summary.provenance, "variant": arm.variant}
            )

    proposal = db.scalar(
        select(AllocationProposal)
        .join(
            Experiment,
            Experiment.id == AllocationProposal.experiment_id,
        )
        .where(
            AllocationProposal.applied_version_id == experiment.campaign_version_id,
            AllocationProposal.workspace_id == experiment.workspace_id,
            AllocationProposal.status == "APPLIED",
            Experiment.workspace_id == experiment.workspace_id,
            Experiment.provenance == experiment.provenance,
        )
    )
    if proposal is not None:
        limitations = (
            "These are separate fixed cohorts. The before/after difference does not establish "
            "a causal effect of budget allocation or represent real-world results."
        )
        db.add(
            CampaignInsight(
                workspace_id=experiment.workspace_id,
                proposal_id=proposal.id,
                before_experiment_id=proposal.experiment_id,
                after_experiment_id=experiment.id,
                evidence={"before": proposal.evidence, "after": summary.model_dump(mode="json")},
                limitations=limitations,
            )
        )
        proposal.status = "MEASURED"
    return summary
