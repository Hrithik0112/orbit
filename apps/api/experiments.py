from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request
from orbit.agents.contracts import Arm
from orbit.db.models import (
    AllocationProposal,
    Campaign,
    CampaignInsight,
    Experiment,
)
from orbit.experiments.cohort import as_utc
from orbit.experiments.contracts import (
    Metrics,
    ProposalDecision,
    ProposalInput,
    Provenance,
    SimulationInput,
)
from orbit.experiments.measurement import finalize, metrics
from orbit.experiments.optimization import (
    AllocationChange,
    apply_version,
    check_proposal,
    decision_fingerprint,
    propose,
)
from orbit.experiments.simulator import simulate
from orbit.review.policy import canonical_hash
from orbit.review.service import ReviewBlocked
from pydantic import BaseModel, ConfigDict, computed_field
from sqlalchemy import select

from apps.api.review import locked_campaign, require_review_state, review_snapshot
from apps.api.workspace import Db, Scope, audit, scoped_record

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}")
CAMPAIGN = "/campaigns/{campaign_id}"


class ExperimentRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    campaign_version_id: UUID
    provenance: Provenance
    starts_at: datetime
    ends_at: datetime
    closed_at: datetime | None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def can_finalize(self) -> bool:
        return self.closed_at is None and datetime.now(UTC) >= as_utc(self.ends_at)


class ProposalRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    experiment_id: UUID
    base_version_id: UUID
    applied_version_id: UUID | None
    status: Literal[
        "INSUFFICIENT_EVIDENCE", "PROPOSED", "APPROVED", "REJECTED", "APPLIED", "MEASURED"
    ]
    evidence: Metrics
    change: AllocationChange
    decision_note: str | None


class InsightEvidence(BaseModel):
    before: Metrics
    after: Metrics


class InsightRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    proposal_id: UUID
    evidence: InsightEvidence
    limitations: str


@router.get(CAMPAIGN + "/experiments")
def experiments(
    campaign_id: UUID,
    db: Db,
    member: Scope,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ExperimentRow]:
    campaign = scoped_record(db, Campaign, member, campaign_id)
    rows = db.scalars(
        select(Experiment)
        .where(
            Experiment.workspace_id == member.workspace_id,
            Experiment.campaign_id == campaign.id,
        )
        .order_by(Experiment.created_at.desc(), Experiment.id)
        .limit(limit)
        .offset(offset)
    )
    return [ExperimentRow.model_validate(row) for row in rows]


@router.get(CAMPAIGN + "/analytics")
def analytics(
    campaign_id: UUID,
    db: Db,
    member: Scope,
    provenance: Provenance = "observed_local",
    experiment_id: UUID | None = None,
    segment: Annotated[str | None, Query(max_length=120)] = None,
    variant: Arm | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> Metrics | None:
    campaign = scoped_record(db, Campaign, member, campaign_id)
    if any(t is not None and (t.tzinfo is None or t.utcoffset() is None) for t in (since, until)):
        raise HTTPException(422, "Use ISO timestamps with a time zone.")
    if since and until and since >= until:
        raise HTTPException(422, "The start must precede the end.")
    query = select(Experiment).where(
        Experiment.workspace_id == member.workspace_id,
        Experiment.campaign_id == campaign.id,
        Experiment.provenance == provenance,
    )
    if experiment_id:
        query = query.where(Experiment.id == experiment_id)
    experiment = db.scalar(query.order_by(Experiment.created_at.desc(), Experiment.id).limit(1))
    if experiment is None:
        if experiment_id:
            raise HTTPException(404, "Experiment not found in this campaign and provenance.")
        return None
    return metrics(db, experiment, segment=segment, variant=variant, since=since, until=until)


@router.post(CAMPAIGN + "/experiments/simulate", status_code=201)
def run_simulation(
    campaign_id: UUID,
    payload: SimulationInput,
    request: Request,
    db: Db,
    member: Scope,
) -> Metrics:
    workspace, campaign = locked_campaign(db, member, campaign_id)
    require_review_state(campaign)
    snapshot = review_snapshot(db, workspace, campaign)
    if not snapshot.passed:
        raise HTTPException(409, "Fix the campaign's hard gates before simulating its assets.")
    try:
        experiment = simulate(db, campaign, snapshot, payload)
    except ReviewBlocked as exc:
        raise HTTPException(409, str(exc)) from exc
    result = metrics(db, experiment)
    audit(db, request, member, "experiment.simulated", experiment.id, snapshot.version.number)
    db.commit()
    return result


@router.post(CAMPAIGN + "/experiments/{experiment_id}/finalize")
def finalize_experiment(
    campaign_id: UUID,
    experiment_id: UUID,
    request: Request,
    db: Db,
    member: Scope,
) -> Metrics:
    _, campaign = locked_campaign(db, member, campaign_id)
    experiment = scoped_record(db, Experiment, member, experiment_id)
    if experiment.campaign_id != campaign.id:
        raise HTTPException(404, "Experiment not found.")
    try:
        result = finalize(db, experiment)
    except ReviewBlocked as exc:
        raise HTTPException(409, str(exc)) from exc
    audit(db, request, member, "experiment.finalized", experiment.id)
    db.commit()
    return result


@router.get(CAMPAIGN + "/proposals")
def campaign_proposals(
    campaign_id: UUID,
    db: Db,
    member: Scope,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ProposalRow]:
    campaign = scoped_record(db, Campaign, member, campaign_id)
    return [
        ProposalRow.model_validate(row)
        for row in db.scalars(
            select(AllocationProposal)
            .where(
                AllocationProposal.workspace_id == member.workspace_id,
                AllocationProposal.campaign_id == campaign.id,
            )
            .order_by(AllocationProposal.created_at.desc(), AllocationProposal.id)
            .limit(limit)
            .offset(offset)
        )
    ]


@router.post(CAMPAIGN + "/optimize", status_code=201)
def optimize(
    campaign_id: UUID,
    payload: ProposalInput,
    request: Request,
    db: Db,
    member: Scope,
) -> ProposalRow:
    workspace, campaign = locked_campaign(db, member, campaign_id)
    experiment = scoped_record(db, Experiment, member, payload.experiment_id)
    if experiment.campaign_id != campaign.id:
        raise HTTPException(404, "Experiment not found.")
    snapshot = review_snapshot(db, workspace, campaign)
    if (
        snapshot.version.id != experiment.campaign_version_id
        or snapshot.snapshot_hash != experiment.snapshot_hash
    ):
        raise HTTPException(
            409, "Optimization requires the measured revisions of the latest campaign version."
        )
    result = metrics(db, experiment)
    evidence = result.model_dump(mode="json")
    evidence_hash = canonical_hash(evidence)
    prior = db.scalar(
        select(AllocationProposal).where(
            AllocationProposal.workspace_id == member.workspace_id,
            AllocationProposal.experiment_id == experiment.id,
            AllocationProposal.base_snapshot_hash == snapshot.snapshot_hash,
            AllocationProposal.evidence_hash == evidence_hash,
        )
    )
    if prior:
        return ProposalRow.model_validate(prior)
    change = propose(snapshot, result, campaign.budget_cents)
    if not snapshot.passed:
        raise HTTPException(409, "Resolve the campaign hard gates before proposing a change.")
    if change.after == change.before:
        status = "INSUFFICIENT_EVIDENCE"
    else:
        status = "PROPOSED"
    proposal = AllocationProposal(
        workspace_id=member.workspace_id,
        campaign_id=campaign.id,
        experiment_id=experiment.id,
        base_version_id=snapshot.version.id,
        base_snapshot_hash=snapshot.snapshot_hash,
        evidence_hash=evidence_hash,
        evidence=evidence,
        change=change.model_dump(mode="json"),
        status=status,
    )
    db.add(proposal)
    db.flush()
    audit(
        db,
        request,
        member,
        "optimization.proposed",
        proposal.id,
        snapshot.version.number,
        status.lower(),
    )
    response = ProposalRow.model_validate(proposal)
    db.commit()
    return response


@router.post("/proposals/{proposal_id}/decision")
def decide_proposal(
    proposal_id: UUID,
    payload: ProposalDecision,
    request: Request,
    db: Db,
    member: Scope,
) -> ProposalRow:
    campaign_id = scoped_record(db, AllocationProposal, member, proposal_id).campaign_id
    workspace, campaign = locked_campaign(db, member, campaign_id)
    proposal = scoped_record(db, AllocationProposal, member, proposal_id)
    db.refresh(proposal)
    if proposal.status != "PROPOSED":
        raise HTTPException(409, "This proposal cannot receive a new decision.")
    if payload.verdict == "APPROVE":
        snapshot = review_snapshot(db, workspace, campaign)
        experiment = scoped_record(db, Experiment, member, proposal.experiment_id)
        try:
            check_proposal(proposal, snapshot, experiment, campaign.budget_cents)
        except ReviewBlocked as exc:
            raise HTTPException(409, str(exc)) from exc
        proposal.decision_hash = decision_fingerprint(proposal)
    elif not payload.note:
        raise HTTPException(422, "Add a reason for rejecting the proposal.")
    proposal.status = "APPROVED" if payload.verdict == "APPROVE" else "REJECTED"
    proposal.reviewer_id = member.user_id
    proposal.decision_note = payload.note
    audit(db, request, member, f"optimization.{proposal.status.lower()}", proposal.id)
    result = ProposalRow.model_validate(proposal)
    db.commit()
    return result


@router.post("/proposals/{proposal_id}/apply")
def apply_proposal(proposal_id: UUID, request: Request, db: Db, member: Scope) -> ProposalRow:
    campaign_id = scoped_record(db, AllocationProposal, member, proposal_id).campaign_id
    workspace, campaign = locked_campaign(db, member, campaign_id)
    proposal = scoped_record(db, AllocationProposal, member, proposal_id)
    db.refresh(proposal)
    if proposal.status in {"APPLIED", "MEASURED"}:
        return ProposalRow.model_validate(proposal)
    require_review_state(campaign)
    if (
        proposal.status != "APPROVED"
        or proposal.reviewer_id is None
        or (decision_fingerprint(proposal) != proposal.decision_hash)
    ):
        raise HTTPException(409, "Approve this exact proposal before applying it.")
    snapshot = review_snapshot(db, workspace, campaign)
    experiment = scoped_record(db, Experiment, member, proposal.experiment_id)
    try:
        change = check_proposal(proposal, snapshot, experiment, campaign.budget_cents)
    except ReviewBlocked as exc:
        raise HTTPException(409, str(exc)) from exc
    version = apply_version(
        db,
        campaign,
        snapshot,
        proposal,
        change,
        actor_id=member.user_id,
        trace_id=request.state.trace_id,
    )
    audit(db, request, member, "optimization.applied", proposal.id, version.number)
    result = ProposalRow.model_validate(proposal)
    db.commit()
    return result


@router.get("/insights")
def insights(
    db: Db,
    member: Scope,
    campaign_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[InsightRow]:
    query = (
        select(CampaignInsight)
        .join(
            AllocationProposal,
            AllocationProposal.id == CampaignInsight.proposal_id,
        )
        .where(
            CampaignInsight.workspace_id == member.workspace_id,
            AllocationProposal.workspace_id == member.workspace_id,
        )
    )
    if campaign_id:
        scoped_record(db, Campaign, member, campaign_id)
        query = query.where(AllocationProposal.campaign_id == campaign_id)
    rows = db.scalars(
        query.order_by(CampaignInsight.created_at.desc(), CampaignInsight.id)
        .limit(limit)
        .offset(offset)
    )
    return [InsightRow.model_validate(row) for row in rows]
