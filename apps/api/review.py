import asyncio
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request
from orbit.config import get_settings
from orbit.db.models import (
    Approval,
    Campaign,
    CampaignVersion,
    Evaluation,
    LaunchRequest,
    Workspace,
)
from orbit.llm.gateway import Gateway, ModelFailure, Usage
from orbit.llm.provider import FixtureProvider
from orbit.review.policy import POLICY_VERSION, Gate
from orbit.review.service import (
    ReviewBlocked,
    Snapshot,
    authorize_execution,
    check_fresh,
    read_snapshot,
)
from orbit.review.state import lock_workspace, supersede
from orbit.workflow.service import make_run
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select

from apps.api.workspace import Db, Scope, audit, scoped_record

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/campaigns/{campaign_id}")
Reason = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
Score = Annotated[int, Field(strict=True, ge=1, le=5)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EvaluateInput(Input):
    campaign_version_id: UUID
    include_rubric: bool = False


class DecisionInput(Input):
    evaluation_id: UUID
    verdict: Literal["APPROVED", "REJECTED"]
    reason: Reason = ""


class LaunchInput(Input):
    approval_id: UUID


class Rubric(Input):
    relevance: Score
    brand_alignment: Score
    clarity: Score
    cta_quality: Score
    groundedness: Score
    explanation: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)
    ]


class RubricResult(BaseModel):
    model: str
    prompt_version: str = "evaluator-v1"
    outcome: str
    duration_ms: int
    input_tokens: int | None
    output_tokens: int | None
    scores: Rubric | None


class ManifestEntry(BaseModel):
    asset_id: UUID
    asset_version_id: UUID
    revision: int
    content_hash: str


class EvaluationResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    campaign_version_id: UUID
    created_at: datetime
    policy_version: str
    plan_hash: str
    snapshot_hash: str
    asset_manifest: list[ManifestEntry]
    passed: bool
    gates: list[Gate]
    rubric: RubricResult | None


class DecisionResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    evaluation_id: UUID
    snapshot_hash: str
    verdict: str
    status: str
    reason: str
    created_at: datetime
    superseded_at: datetime | None


class ReviewResult(BaseModel):
    snapshot_hash: str
    evaluation: EvaluationResult | None
    evaluation_current: bool
    decision: DecisionResult | None
    approval_current: bool
    evaluation_decided: bool
    rubric_available: bool


class LaunchResult(BaseModel):
    id: UUID
    run_id: UUID
    approval_id: UUID
    snapshot_hash: str
    status: Literal["AUTHORIZED"] = "AUTHORIZED"
    simulation_mode: Literal[True] = True


def review_snapshot(db: Db, workspace: Workspace, campaign: Campaign) -> Snapshot:
    try:
        return read_snapshot(db, workspace, campaign)
    except ReviewBlocked as exc:
        raise HTTPException(409, str(exc)) from exc


def require_review_state(campaign: Campaign) -> None:
    if campaign.status not in {"REVIEW_READY", "APPROVED", "CANCELLED", "COMPLETED", "FAILED"}:
        raise HTTPException(
            409, "Wait for the current generation job before reviewing the campaign."
        )


def latest_evaluation(db: Db, campaign: Campaign, snapshot: Snapshot) -> Evaluation | None:
    return db.scalar(
        select(Evaluation)
        .where(
            Evaluation.workspace_id == campaign.workspace_id,
            Evaluation.campaign_version_id == snapshot.version.id,
        )
        .order_by(Evaluation.created_at.desc(), Evaluation.id.desc())
        .limit(1)
    )


def latest_decision(db: Db, campaign: Campaign) -> Approval | None:
    return db.scalar(
        select(Approval)
        .where(
            Approval.workspace_id == campaign.workspace_id,
            Approval.campaign_id == campaign.id,
        )
        .order_by(Approval.created_at.desc(), Approval.id.desc())
        .limit(1)
    )


def locked_campaign(db: Db, member: Scope, campaign_id: UUID) -> tuple[Workspace, Campaign]:
    workspace = lock_workspace(db, member.workspace_id)
    return workspace, scoped_record(db, Campaign, member, campaign_id, lock=True)


@router.get("/review")
def review(campaign_id: UUID, db: Db, member: Scope) -> ReviewResult:
    workspace, campaign = locked_campaign(db, member, campaign_id)
    snapshot = review_snapshot(db, workspace, campaign)
    evaluation = latest_evaluation(db, campaign, snapshot)
    decision = latest_decision(db, campaign)
    return ReviewResult(
        snapshot_hash=snapshot.snapshot_hash,
        evaluation=EvaluationResult.model_validate(evaluation) if evaluation else None,
        evaluation_current=evaluation is not None and check_fresh(snapshot, evaluation),
        decision=DecisionResult.model_validate(decision) if decision else None,
        approval_current=(
            decision is not None
            and decision.status == "APPROVED"
            and campaign.status
            in {"APPROVED", "ACTIVE", "PAUSED", "CANCELLED", "COMPLETED", "FAILED"}
            and decision.snapshot_hash == snapshot.snapshot_hash
            and snapshot.passed
        ),
        evaluation_decided=(
            evaluation is not None
            and db.scalar(
                select(Approval.id).where(
                    Approval.workspace_id == member.workspace_id,
                    Approval.evaluation_id == evaluation.id,
                )
            )
            is not None
        ),
        rubric_available=get_settings().model_provider == "ollama",
    )


@router.get("/evaluations")
def evaluation_history(
    campaign_id: UUID,
    db: Db,
    member: Scope,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[EvaluationResult]:
    campaign = scoped_record(db, Campaign, member, campaign_id)
    rows = db.scalars(
        select(Evaluation)
        .join(
            CampaignVersion,
            Evaluation.campaign_version_id == CampaignVersion.id,
        )
        .where(
            CampaignVersion.campaign_id == campaign.id,
            CampaignVersion.workspace_id == member.workspace_id,
            Evaluation.workspace_id == member.workspace_id,
        )
        .order_by(Evaluation.created_at.desc(), Evaluation.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return [EvaluationResult.model_validate(row) for row in rows]


@router.get("/approvals")
def decision_history(
    campaign_id: UUID,
    db: Db,
    member: Scope,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[DecisionResult]:
    campaign = scoped_record(db, Campaign, member, campaign_id)
    rows = db.scalars(
        select(Approval)
        .where(
            Approval.workspace_id == member.workspace_id,
            Approval.campaign_id == campaign.id,
        )
        .order_by(Approval.created_at.desc(), Approval.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return [DecisionResult.model_validate(row) for row in rows]


def request_rubric(snapshot: Snapshot) -> RubricResult:
    settings = get_settings()
    usage = Usage()
    gateway = Gateway(settings, FixtureProvider({}))
    scores = None
    try:
        scores = asyncio.run(
            gateway.generate(
                Rubric,
                prompt_version="evaluator-v1",
                context=snapshot.rubric_input,
                validate=lambda _: None,
                usage=usage,
                timeout_seconds=20,
            )
        )
    except ModelFailure:
        # Advisory model failures never block a hard-gate evaluation.
        pass
    return RubricResult(
        model=gateway.model,
        outcome=usage.outcome,
        duration_ms=usage.duration_ms,
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        scores=scores,
    )


@router.post("/evaluate", status_code=201)
def evaluate(
    campaign_id: UUID,
    payload: EvaluateInput,
    request: Request,
    db: Db,
    member: Scope,
) -> EvaluationResult:
    workspace, campaign = locked_campaign(db, member, campaign_id)
    require_review_state(campaign)
    snapshot = review_snapshot(db, workspace, campaign)
    if snapshot.version.id != payload.campaign_version_id:
        raise HTTPException(409, "This is no longer the current campaign version.")
    rubric = None
    if payload.include_rubric:
        if get_settings().model_provider != "ollama":
            raise HTTPException(422, "Enable local Ollama to request an optional rubric.")
        if snapshot.passed:
            before = snapshot.snapshot_hash
            db.rollback()
            rubric = request_rubric(snapshot)
            workspace, campaign = locked_campaign(db, member, campaign_id)
            require_review_state(campaign)
            snapshot = review_snapshot(db, workspace, campaign)
            if before != snapshot.snapshot_hash or not snapshot.passed:
                raise HTTPException(409, "The draft changed during evaluation. Evaluate it again.")

    previous = latest_decision(db, campaign)
    if (
        previous is not None
        and previous.status == "APPROVED"
        and (previous.snapshot_hash != snapshot.snapshot_hash or not snapshot.passed)
    ):
        supersede(db, campaign, actor_id=member.user_id, trace_id=request.state.trace_id)
        campaign.status = "REVIEW_READY"
    evaluation = Evaluation(
        workspace_id=member.workspace_id,
        campaign_version_id=snapshot.version.id,
        actor_id=member.user_id,
        trace_id=request.state.trace_id,
        policy_version=POLICY_VERSION,
        plan_hash=snapshot.plan_hash,
        snapshot_hash=snapshot.snapshot_hash,
        asset_manifest=snapshot.asset_manifest,
        passed=snapshot.passed,
        gates=[gate.model_dump(mode="json") for gate in snapshot.gates],
        rubric=rubric.model_dump(mode="json") if rubric else None,
        created_at=datetime.now(UTC),
    )
    db.add(evaluation)
    db.flush()
    audit(
        db,
        request,
        member,
        "campaign.evaluated",
        evaluation.id,
        snapshot.version.number,
        "passed" if snapshot.passed else "blocked",
    )
    result = EvaluationResult.model_validate(evaluation)
    db.commit()
    return result


@router.post("/approvals", status_code=201)
def decide(
    campaign_id: UUID,
    payload: DecisionInput,
    request: Request,
    db: Db,
    member: Scope,
) -> DecisionResult:
    if payload.verdict == "REJECTED" and not payload.reason:
        raise HTTPException(422, "Add a reason for rejecting the draft.")
    workspace, campaign = locked_campaign(db, member, campaign_id)
    require_review_state(campaign)
    snapshot = review_snapshot(db, workspace, campaign)
    evaluation = latest_evaluation(db, campaign, snapshot)
    if (
        evaluation is None
        or evaluation.id != payload.evaluation_id
        or not check_fresh(snapshot, evaluation)
    ):
        raise HTTPException(
            409, "The evaluation is missing or stale. Evaluate the current draft again."
        )
    if payload.verdict == "APPROVED" and not (evaluation.passed and snapshot.passed):
        raise HTTPException(409, "Resolve all failed hard gates before approving the draft.")
    if (
        db.scalar(
            select(Approval.id).where(
                Approval.workspace_id == member.workspace_id,
                Approval.evaluation_id == evaluation.id,
            )
        )
        is not None
    ):
        raise HTTPException(409, "This evaluation already has a decision. Evaluate again first.")
    supersede(db, campaign, actor_id=member.user_id, trace_id=request.state.trace_id)
    approval = Approval(
        workspace_id=member.workspace_id,
        campaign_id=campaign.id,
        evaluation_id=evaluation.id,
        reviewer_id=member.user_id,
        trace_id=request.state.trace_id,
        snapshot_hash=snapshot.snapshot_hash,
        verdict=payload.verdict,
        status=payload.verdict,
        reason=payload.reason,
        created_at=datetime.now(UTC),
    )
    db.add(approval)
    db.flush()
    campaign.status = "APPROVED" if payload.verdict == "APPROVED" else "REVIEW_READY"
    audit(
        db,
        request,
        member,
        f"campaign.{payload.verdict.lower()}",
        approval.id,
        snapshot.version.number,
    )
    result = DecisionResult.model_validate(approval)
    db.commit()
    return result


@router.post("/launch", status_code=202)
def launch(
    campaign_id: UUID,
    payload: LaunchInput,
    request: Request,
    db: Db,
    member: Scope,
    idempotency_key: Annotated[
        str, Header(min_length=8, max_length=100, pattern=r"^[A-Za-z0-9._-]+$")
    ],
) -> LaunchResult:
    workspace, campaign = locked_campaign(db, member, campaign_id)
    try:
        snapshot = authorize_execution(
            db,
            workspace,
            campaign,
            approval_id=payload.approval_id,
            simulation_mode=get_settings().simulation_mode,
        )
    except ReviewBlocked as exc:
        audit(db, request, member, "launch.blocked", campaign.id, result="blocked")
        db.commit()
        raise HTTPException(409, str(exc)) from exc

    launch = db.scalar(
        select(LaunchRequest).where(
            LaunchRequest.workspace_id == member.workspace_id,
            LaunchRequest.campaign_id == campaign.id,
            LaunchRequest.idempotency_key == idempotency_key,
        )
    )
    if launch is not None:
        if (
            launch.approval_id != payload.approval_id
            or launch.snapshot_hash != snapshot.snapshot_hash
        ):
            raise HTTPException(409, "This launch key is already assigned to another approval.")
    else:
        launch = LaunchRequest(
            workspace_id=member.workspace_id,
            campaign_id=campaign.id,
            approval_id=payload.approval_id,
            actor_id=member.user_id,
            trace_id=request.state.trace_id,
            idempotency_key=idempotency_key,
            snapshot_hash=snapshot.snapshot_hash,
        )
        db.add(launch)
        db.flush()
        audit(db, request, member, "launch.authorized", launch.id, snapshot.version.number)
    try:
        run = make_run(db, campaign, launch, snapshot, get_settings())
    except ReviewBlocked as exc:
        raise HTTPException(409, str(exc)) from exc
    response = LaunchResult(
        id=launch.id,
        run_id=run.id,
        approval_id=launch.approval_id,
        snapshot_hash=launch.snapshot_hash,
    )
    db.commit()
    return response
