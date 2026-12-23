import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from orbit.agents.contracts import (
    Arm,
    AssetContent,
    Channel,
    ClaimContext,
    GenerationContext,
    GenerationInput,
    PersonaContext,
    RetrievalNote,
    Strategy,
)
from orbit.agents.jobs import (
    ACTIVE,
    QUEUE_SECONDS,
    append_asset_version,
    expire,
    fail,
    last_version,
    locked_job,
    now,
)
from orbit.config import get_settings
from orbit.db.models import (
    Asset,
    AssetVersion,
    Campaign,
    CampaignVersion,
    Claim,
    GenerationJob,
    Persona,
    Product,
    Workspace,
)
from orbit.db.session import engine_for
from orbit.retrieval.search import retrieve
from orbit.review.state import lock_workspace, supersede
from orbit.workers.app import publish_generation
from pydantic import BaseModel, Field
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from apps.api.workspace import Db, Scope, audit, scoped_record

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}")
CAMPAIGN = "/campaigns/{campaign_id}"


class JobResponse(BaseModel):
    id: UUID
    status: Literal["QUEUED", "RUNNING", "SUCCEEDED", "FAILED"]
    stage: str
    sequence: int
    error_code: str | None
    error_message: str | None


class RevisionResponse(BaseModel):
    number: int
    content: AssetContent
    content_hash: str
    checks: list[str]


class AssetResponse(BaseModel):
    id: UUID
    persona_id: UUID
    variant: Arm
    channel: Channel
    revision: RevisionResponse


class VersionResponse(BaseModel):
    id: UUID
    number: int
    plan: Strategy
    product_name: str
    personas: list[PersonaContext]
    claims: list[ClaimContext]
    assets: list[AssetResponse]


class AssetEdit(AssetContent):
    expected_revision: Annotated[int, Field(strict=True, ge=1)]


def job_response(job: GenerationJob) -> JobResponse:
    return JobResponse.model_validate(
        {
            "id": job.id,
            "status": job.status,
            "stage": job.stage,
            "sequence": job.event_sequence,
            "error_code": job.error_code,
            "error_message": job.error_message,
        }
    )


def revision_response(row: AssetVersion) -> RevisionResponse:
    return RevisionResponse(
        number=row.number,
        content=AssetContent.model_validate(row.content),
        content_hash=row.content_hash,
        checks=row.checks,
    )


def latest_job(db: Session, campaign: Campaign) -> GenerationJob | None:
    return db.scalar(
        select(GenerationJob)
        .where(
            GenerationJob.campaign_id == campaign.id,
            GenerationJob.workspace_id == campaign.workspace_id,
        )
        .order_by(GenerationJob.created_at.desc(), GenerationJob.id.desc())
        .limit(1)
    )


@router.post(CAMPAIGN + "/generate", status_code=202)
def generate(
    campaign_id: UUID,
    payload: GenerationInput,
    request: Request,
    db: Db,
    member: Scope,
) -> JobResponse:
    lock_workspace(db, member.workspace_id)
    campaign = scoped_record(db, Campaign, member, campaign_id, lock=True)
    previous = latest_job(db, campaign)
    if previous is not None and previous.status in ACTIVE:
        db.refresh(previous, with_for_update=True)
        expire(db, campaign, previous)
        if previous.status in ACTIVE:
            return job_response(previous)
    if campaign.status not in {
        "DRAFT",
        "REVIEW_READY",
        "APPROVED",
        "COMPLETED",
        "CANCELLED",
        "FAILED",
    }:
        raise HTTPException(409, "This campaign cannot generate a new draft in its current state.")

    product = scoped_record(db, Product, member, payload.product_id)
    personas = [scoped_record(db, Persona, member, key) for key in payload.persona_ids]
    claims = db.scalars(
        select(Claim)
        .where(
            Claim.workspace_id == member.workspace_id,
            Claim.product_id == product.id,
            Claim.active.is_(True),
        )
        .order_by(Claim.id)
        .limit(31)
    ).all()
    if len(claims) > 30:
        raise HTTPException(422, "Select a product with at most 30 active claims.")
    workspace = db.get(Workspace, member.workspace_id)
    assert workspace is not None
    evidence = retrieve(
        db, member.workspace_id, campaign.objective[:500], product_id=product.id, limit=5
    )
    context = GenerationContext(
        campaign_name=campaign.name,
        objective=campaign.objective,
        budget_cents=campaign.budget_cents,
        product_id=product.id,
        product_name=product.name,
        product_description=product.description,
        brand_rules=workspace.brand_rules,
        personas=[
            PersonaContext(id=p.id, name=p.name, description=p.description) for p in personas
        ],
        retrieval=[
            RetrievalNote(source_id=e.source_id, kind=e.kind, evidence=e.body[:1200])
            for e in evidence
        ],
        claims=[
            ClaimContext(id=c.id, statement=c.statement, revision=c.revision, source=c.source)
            for c in claims
        ],
    )
    if len(context.model_dump_json().encode()) > 24_000:
        raise HTTPException(
            422, "Shorten the selected product, personas, or claims before generating."
        )
    settings = get_settings()
    workspace_id = member.workspace_id
    job = GenerationJob(
        workspace_id=workspace_id,
        campaign_id=campaign.id,
        actor_id=member.user_id,
        trace_id=request.state.trace_id,
        status="QUEUED",
        stage="queued",
        event_sequence=1,
        context=context.model_dump(mode="json"),
        provider=settings.model_provider,
        model=settings.ollama_model if settings.model_provider == "ollama" else "fixture",
        created_at=now(),
        expires_at=now() + timedelta(seconds=QUEUE_SECONDS),
    )
    supersede(db, campaign, actor_id=member.user_id, trace_id=request.state.trace_id)
    campaign.status = "GENERATING"
    db.add(job)
    db.flush()
    audit(db, request, member, "generation.queued", campaign.id)
    response = job_response(job)
    db.commit()
    try:
        publish_generation(response.id, workspace_id)
    except Exception:
        locked = locked_job(db, response.id, workspace_id)
        if locked is not None and locked[1].status == "QUEUED":
            campaign, job = locked
            fail(
                db,
                campaign,
                job,
                "QUEUE_UNAVAILABLE",
                "The generation queue is unavailable. Try again.",
            )
            response = job_response(job)
            db.commit()
    return response


@router.get(CAMPAIGN + "/generation")
def generation_status(campaign_id: UUID, db: Db, member: Scope) -> JobResponse | None:
    campaign = scoped_record(db, Campaign, member, campaign_id)
    job = latest_job(db, campaign)
    if job is None:
        return None
    if job.status in ACTIVE and job.expires_at.replace(tzinfo=UTC) <= now():
        return job_response_for_stream(job.id, member.workspace_id)
    return job_response(job)


def job_response_for_stream(job_id: UUID, workspace_id: UUID) -> JobResponse | None:
    with Session(engine_for(get_settings().database_url)) as db:
        job = db.scalar(
            select(GenerationJob).where(
                GenerationJob.id == job_id,
                GenerationJob.workspace_id == workspace_id,
            )
        )
        if job is None:
            return None
        if job.status in ACTIVE and job.expires_at.replace(tzinfo=UTC) <= now():
            db.rollback()
            locked = locked_job(db, job_id, workspace_id)
            if locked is None:
                return None
            campaign, job = locked
            if expire(db, campaign, job):
                db.flush()
                response = job_response(job)
                db.commit()
                return response
        return job_response(job)


@router.get(CAMPAIGN + "/generation/{job_id}/stream")
def generation_stream(
    campaign_id: UUID,
    job_id: UUID,
    request: Request,
    db: Db,
    member: Scope,
    last_event_id: Annotated[str | None, Header()] = None,
) -> StreamingResponse:
    job = scoped_record(db, GenerationJob, member, job_id)
    if job.campaign_id != campaign_id:
        raise HTTPException(404, "Generation job not found.")
    workspace_id = member.workspace_id
    cursor = (
        int(last_event_id)
        if last_event_id
        and last_event_id.isascii()
        and (last_event_id.isdigit() and len(last_event_id) <= 9)
        else 0
    )
    db.rollback()

    async def events() -> AsyncIterator[str]:
        previous = cursor
        yield "retry: 1500\n\n"
        for tick in range(25):
            if await request.is_disconnected():
                break
            result = await asyncio.to_thread(job_response_for_stream, job_id, workspace_id)
            if result is None:
                break
            if result.sequence > previous or result.status not in ACTIVE:
                yield f"id: {result.sequence}\ndata: {result.model_dump_json()}\n\n"
                previous = result.sequence
            elif tick % 8 == 0:
                yield ": keep-alive\n\n"
            if result.status not in ACTIVE:
                break
            await asyncio.sleep(1)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get(CAMPAIGN + "/versions")
def campaign_versions(
    campaign_id: UUID,
    db: Db,
    member: Scope,
    version: Annotated[int | None, Query(ge=1)] = None,
) -> list[VersionResponse]:
    campaign = scoped_record(db, Campaign, member, campaign_id)
    query = (
        select(CampaignVersion, GenerationJob)
        .join(
            GenerationJob,
            and_(
                GenerationJob.id == CampaignVersion.job_id,
                GenerationJob.workspace_id == CampaignVersion.workspace_id,
            ),
        )
        .where(
            CampaignVersion.campaign_id == campaign.id,
            CampaignVersion.workspace_id == member.workspace_id,
        )
    )
    if version is not None:
        query = query.where(CampaignVersion.number == version)
    rows = db.execute(query.order_by(CampaignVersion.number.desc()).limit(20))
    output = []
    for campaign_version, job in rows:
        ctx = GenerationContext.model_validate(job.context)
        revisions = db.execute(
            select(Asset, AssetVersion)
            .join(
                AssetVersion,
                and_(
                    AssetVersion.asset_id == Asset.id,
                    AssetVersion.number == Asset.revision,
                    AssetVersion.workspace_id == Asset.workspace_id,
                ),
            )
            .where(
                Asset.workspace_id == member.workspace_id,
                Asset.campaign_version_id == campaign_version.id,
            )
            .order_by(Asset.persona_id, Asset.variant, Asset.channel)
        )
        output.append(
            VersionResponse(
                id=campaign_version.id,
                number=campaign_version.number,
                plan=Strategy.model_validate(campaign_version.plan),
                product_name=ctx.product_name,
                personas=ctx.personas,
                claims=ctx.claims,
                assets=[
                    AssetResponse.model_validate(
                        {
                            "id": asset.id,
                            "persona_id": asset.persona_id,
                            "variant": asset.variant,
                            "channel": asset.channel,
                            "revision": revision_response(revision),
                        }
                    )
                    for asset, revision in revisions
                ],
            )
        )
    return output


@router.get("/assets/{asset_id}/versions")
def asset_versions(asset_id: UUID, db: Db, member: Scope) -> list[RevisionResponse]:
    asset = scoped_record(db, Asset, member, asset_id)
    versions = db.scalars(
        select(AssetVersion)
        .where(
            AssetVersion.asset_id == asset.id,
            AssetVersion.workspace_id == member.workspace_id,
        )
        .order_by(AssetVersion.number.desc())
        .limit(50)
    )
    return [revision_response(row) for row in versions]


@router.patch("/assets/{asset_id}")
def edit_asset(
    asset_id: UUID,
    payload: AssetEdit,
    request: Request,
    db: Db,
    member: Scope,
) -> RevisionResponse:
    asset = scoped_record(db, Asset, member, asset_id)
    version = scoped_record(db, CampaignVersion, member, asset.campaign_version_id)
    campaign = scoped_record(db, Campaign, member, version.campaign_id, lock=True)
    db.refresh(asset, with_for_update=True)
    latest = last_version(db, campaign)
    if (
        campaign.status not in {"REVIEW_READY", "APPROVED", "COMPLETED", "CANCELLED", "FAILED"}
        or latest is None
        or latest.id != version.id
    ):
        raise HTTPException(409, "Only assets in the current review version can be edited.")
    if payload.expected_revision != asset.revision:
        raise HTTPException(409, "This asset has a newer revision. Refresh before editing.")
    job = scoped_record(db, GenerationJob, member, version.job_id)
    ctx = GenerationContext.model_validate(job.context)
    active = {
        key: revision
        for key, revision in db.execute(
            select(Claim.id, Claim.revision).where(
                Claim.workspace_id == member.workspace_id,
                Claim.product_id == ctx.product_id,
                Claim.active.is_(True),
                Claim.id.in_([claim.id for claim in ctx.claims]),
            )
        ).all()
    }
    approved = {claim.id for claim in ctx.claims if active.get(claim.id) == claim.revision}
    try:
        content = AssetContent.model_validate(payload.model_dump(exclude={"expected_revision"}))
        revision = append_asset_version(db, asset, content, approved)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    supersede(db, campaign, actor_id=member.user_id, trace_id=request.state.trace_id)
    campaign.status = "REVIEW_READY"
    audit(db, request, member, "asset.revised", asset.id, revision.number)
    db.flush()
    response = revision_response(revision)
    db.commit()
    return response
