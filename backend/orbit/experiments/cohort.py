from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from orbit.agents.contracts import Strategy
from orbit.db.models import Campaign, Contact, Experiment, ExperimentAssignment
from orbit.experiments.contracts import MinimumPerArm, Provenance, SimulationInput
from orbit.review.policy import canonical_hash
from orbit.review.service import ReviewBlocked, Snapshot
from orbit.workflow.channels import test_recipient


def as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def candidates(
    db: Session,
    campaign: Campaign,
    segment: str,
    cap: int,
) -> list[Contact]:
    rows = db.scalars(
        select(Contact)
        .where(
            Contact.workspace_id == campaign.workspace_id,
            Contact.synthetic.is_(True),
            Contact.segment == segment,
        )
        .order_by(Contact.email, Contact.id)
    ).yield_per(100)
    eligible = []
    for row in rows:
        if test_recipient(row.email):
            eligible.append(row)
            if len(eligible) == cap:
                break
    return eligible


def freeze_cohort(
    db: Session,
    campaign: Campaign,
    snapshot: Snapshot,
    provenance: Provenance,
    *,
    configuration: SimulationInput | None = None,
    timestamp: datetime | None = None,
) -> Experiment:
    """Freeze eligibility, assignments, horizon and simulated budget under the campaign lock."""
    existing = db.scalar(
        select(Experiment).where(
            Experiment.workspace_id == campaign.workspace_id,
            Experiment.campaign_version_id == snapshot.version.id,
            Experiment.provenance == provenance,
            Experiment.snapshot_hash == snapshot.snapshot_hash,
        )
    )
    config = {} if configuration is None else configuration.model_dump(mode="json")
    if existing:
        if existing.configuration != config:
            raise ReviewBlocked("This version already has a simulation with a fixed configuration.")
        return existing
    if (provenance == "simulated") != (configuration is not None):
        raise ValueError("Simulation configuration must match experiment provenance.")

    current = timestamp or datetime.now(UTC)
    plan = Strategy.model_validate(snapshot.version.plan)
    period = timedelta(days=plan.attribution_days)
    start, end = (
        (current, current + period) if configuration is None else (current - period, current)
    )
    seed = configuration.seed if configuration else 0
    salt = canonical_hash([str(campaign.id), snapshot.version.number, provenance, seed])
    segments = {p.id: p.name for p in snapshot.context.personas}
    allocations = [
        {
            "persona_id": str(a.persona_id),
            "segment": segments[a.persona_id],
            "variant": v.key,
            "budget_cents": v.budget_cents,
        }
        for a in plan.audiences
        for v in a.variants
    ]
    experiment = Experiment(
        workspace_id=campaign.workspace_id,
        campaign_id=campaign.id,
        campaign_version_id=snapshot.version.id,
        provenance=provenance,
        snapshot_hash=snapshot.snapshot_hash,
        metric="trial_signup",
        hypothesis="Trial signup rates differ between A and B for the fixed eligible cohort.",
        salt=salt,
        starts_at=start,
        ends_at=end,
        min_per_arm=MinimumPerArm,
        allocations=allocations,
        configuration=config,
    )
    db.add(experiment)
    db.flush()
    cap = configuration.max_contacts_per_persona if configuration else 2
    enrolled: set[UUID] = set()
    for persona in sorted(snapshot.context.personas, key=lambda p: p.id):
        cohort = sorted(
            candidates(db, campaign, persona.name, cap * 2),
            key=lambda row: canonical_hash([salt, str(persona.id), row.email]),
        )
        distinct = [contact for contact in cohort if contact.id not in enrolled][:cap]
        for index, contact in enumerate(distinct):
            enrolled.add(contact.id)
            db.add(
                ExperimentAssignment(
                    workspace_id=campaign.workspace_id,
                    experiment_id=experiment.id,
                    contact_id=contact.id,
                    persona_id=persona.id,
                    segment=persona.name,
                    variant="A" if index % 2 == 0 else "B",
                )
            )
    if not enrolled:
        raise ReviewBlocked("Import synthetic contacts whose segments match a selected persona.")
    db.flush()
    return experiment
