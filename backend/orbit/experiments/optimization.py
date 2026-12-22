from collections import defaultdict
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from orbit.agents.contracts import Arm, AssetContent, Strategy
from orbit.agents.jobs import append_asset_version
from orbit.db.models import (
    AllocationProposal,
    Asset,
    AssetVersion,
    Campaign,
    CampaignVersion,
    Experiment,
    GenerationJob,
)
from orbit.experiments.contracts import Allocation, Metrics
from orbit.review.policy import canonical_hash
from orbit.review.service import ReviewBlocked, Snapshot
from orbit.review.state import supersede

POLICY: Literal["allocation-v1"] = "allocation-v1"


class AllocationChange(BaseModel):
    policy: Literal["allocation-v1"] = POLICY
    winner: Arm | None = None
    before: list[Allocation]
    after: list[Allocation]
    hypothesis: str
    uncertainty: str
    expected_effect: str
    reason: str


def allocations_for(snapshot: Snapshot) -> list[Allocation]:
    plan = Strategy.model_validate(snapshot.version.plan)
    names = {persona.id: persona.name for persona in snapshot.context.personas}
    return [
        Allocation(
            persona_id=audience.persona_id,
            segment=names[audience.persona_id],
            variant=variant.key,
            budget_cents=variant.budget_cents,
        )
        for audience in plan.audiences
        for variant in audience.variants
    ]


def validate_change(change: AllocationChange, baseline: list[Allocation], total: int) -> None:
    if change.winner not in {"A", "B"} or change.before != baseline or len(baseline) != 4:
        raise ReviewBlocked(
            "The proposed allocation does not match the approved experiment baseline."
        )
    before = {(a.persona_id, a.variant): a for a in baseline}
    after = {(a.persona_id, a.variant): a for a in change.after}
    if (
        len(change.after) != 4
        or set(before) != set(after)
        or sum(a.budget_cents for a in after.values()) != total
    ):
        raise ReviewBlocked("The proposed allocations must preserve the campaign budget and arms.")
    changed = False
    for persona in {key[0] for key in before}:
        first, second = before[persona, "A"], before[persona, "B"]
        old_total = first.budget_cents + second.budget_cents
        minimum = (old_total + 4) // 5
        new_arms = [after[persona, "A"], after[persona, "B"]]
        if sum(arm.budget_cents for arm in new_arms) != old_total:
            raise ReviewBlocked("Each persona's total allocation must stay fixed.")
        for arm in new_arms:
            previous = before[persona, arm.variant]
            if (
                arm.segment != previous.segment
                or not minimum <= arm.budget_cents <= old_total - minimum
            ):
                raise ReviewBlocked("Each arm must keep 20–80% of its persona budget.")
            delta = arm.budget_cents - previous.budget_cents
            if (
                abs(delta) > old_total // 10
                or (delta > 0 and arm.variant != change.winner)
                or (delta < 0 and arm.variant == change.winner)
            ):
                raise ReviewBlocked(
                    "At most 10% of each persona budget can move toward the winning arm."
                )
            changed |= delta != 0
    if not changed:
        raise ReviewBlocked("There is no budget headroom for this proposal.")


def propose(snapshot: Snapshot, evidence: Metrics, total: int) -> AllocationChange:
    baseline = allocations_for(snapshot)
    winner = evidence.comparison.winner
    change = AllocationChange(
        winner=winner,
        before=baseline,
        after=baseline,
        hypothesis=evidence.hypothesis,
        uncertainty=evidence.comparison.explanation,
        expected_effect="No allocation change is supported by the current evidence.",
        reason=evidence.comparison.explanation,
    )
    if winner is None or not evidence.closed or evidence.comparison.status != "WINNER":
        return change

    per_persona: dict[UUID, dict[str, Allocation]] = defaultdict(dict)
    for allocation in baseline:
        per_persona[allocation.persona_id][allocation.variant] = allocation
    next_values: dict[tuple[UUID, Arm], int] = {}
    for persona, pair in per_persona.items():
        losing = pair["A" if winner == "B" else "B"]
        gaining = pair[winner]
        total_persona = losing.budget_cents + gaining.budget_cents
        floor = (total_persona + 4) // 5
        move = max(0, min(total_persona // 10, losing.budget_cents - floor))
        next_values[persona, losing.variant] = losing.budget_cents - move
        next_values[persona, gaining.variant] = gaining.budget_cents + move

    change.after = [
        row.model_copy(update={"budget_cents": next_values[row.persona_id, row.variant]})
        for row in baseline
    ]
    try:
        validate_change(change, baseline, total)
    except ReviewBlocked as exc:
        change.reason = str(exc)
        change.after = baseline
        return change

    change.reason = f"Shift a bounded share of simulated budget toward variant {winner}."
    change.expected_effect = (
        "If the fixed-cohort difference holds in a future run and spend can be deployed at the "
        "same efficiency, the winning arm receives a larger share of spend. Lift is unestimated."
    )
    return change


def decision_fingerprint(proposal: AllocationProposal) -> str:
    return canonical_hash(
        {
            "base": proposal.base_snapshot_hash,
            "evidence": proposal.evidence_hash,
            "change": proposal.change,
        }
    )


def check_proposal(
    proposal: AllocationProposal,
    snapshot: Snapshot,
    experiment: Experiment,
    total: int,
) -> AllocationChange:
    if not snapshot.passed or (
        proposal.base_version_id != snapshot.version.id
        or experiment.snapshot_hash != snapshot.snapshot_hash
        or proposal.base_snapshot_hash != snapshot.snapshot_hash
    ):
        raise ReviewBlocked("The measured campaign snapshot changed. Run a new experiment first.")
    if experiment.final_summary is None or (
        canonical_hash(experiment.final_summary) != proposal.evidence_hash
        or canonical_hash(proposal.evidence) != proposal.evidence_hash
    ):
        raise ReviewBlocked("The proposal does not match finalized experiment evidence.")
    try:
        change = AllocationChange.model_validate(proposal.change)
        evidence = Metrics.model_validate(proposal.evidence)
    except ValidationError as exc:
        raise ReviewBlocked("The proposal data is invalid.") from exc
    if evidence.comparison.status != "WINNER" or change.winner != evidence.comparison.winner:
        raise ReviewBlocked("The experiment does not support the proposed winning arm.")
    validate_change(change, allocations_for(snapshot), total)
    return change


def apply_version(
    db: Session,
    campaign: Campaign,
    snapshot: Snapshot,
    proposal: AllocationProposal,
    change: AllocationChange,
    *,
    actor_id: UUID,
    trace_id: str,
) -> CampaignVersion:
    plan = Strategy.model_validate(snapshot.version.plan)
    budget = {(a.persona_id, a.variant): a.budget_cents for a in change.after}
    for audience in plan.audiences:
        for variant in audience.variants:
            variant.budget_cents = budget[audience.persona_id, variant.key]
    current = datetime.now(UTC)
    job = GenerationJob(
        workspace_id=campaign.workspace_id,
        campaign_id=campaign.id,
        actor_id=actor_id,
        trace_id=trace_id,
        status="SUCCEEDED",
        stage="complete",
        event_sequence=1,
        context=snapshot.context.model_dump(mode="json"),
        provider="allocation",
        model=POLICY,
        expires_at=current,
        created_at=current,
    )
    db.add(job)
    db.flush()
    version = CampaignVersion(
        workspace_id=campaign.workspace_id,
        campaign_id=campaign.id,
        job_id=job.id,
        number=snapshot.version.number + 1,
        plan=plan.model_dump(mode="json"),
    )
    db.add(version)
    db.flush()
    approved = {claim.id for claim in snapshot.context.claims}
    for row in snapshot.asset_manifest:
        source = db.scalars(
            select(AssetVersion).where(
                AssetVersion.id == UUID(row["asset_version_id"]),
                AssetVersion.workspace_id == campaign.workspace_id,
            )
        ).one()
        asset = Asset(
            workspace_id=campaign.workspace_id,
            campaign_version_id=version.id,
            variant=row["variant"],
            persona_id=UUID(row["persona_id"]),
            channel=row["channel"],
            revision=0,
        )
        db.add(asset)
        db.flush()
        append_asset_version(db, asset, AssetContent.model_validate(source.content), approved)
    supersede(db, campaign, actor_id=actor_id, trace_id=trace_id)
    campaign.status = "REVIEW_READY"
    proposal.applied_version_id = version.id
    proposal.status = "APPLIED"
    return version
