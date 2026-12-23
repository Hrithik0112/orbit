"""Persist generation state separately from queue delivery and model execution."""

import asyncio
import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from orbit.agents.contracts import (
    AssetBatch,
    AssetContent,
    GenerationContext,
    Strategy,
    planner_input,
)
from orbit.agents.fixtures import fixture_outputs
from orbit.agents.validation import validate_asset, validate_assets, validate_strategy
from orbit.config import get_settings
from orbit.db.models import (
    AgentRun,
    Asset,
    AssetVersion,
    AuditEvent,
    Campaign,
    CampaignVersion,
    GenerationJob,
)
from orbit.db.session import engine_for
from orbit.llm.gateway import Gateway, ModelFailure, Usage
from orbit.llm.provider import FixtureProvider
from orbit.review.policy import NEUTRAL_COPY

log = logging.getLogger(__name__)
ACTIVE = {"QUEUED", "RUNNING"}
QUEUE_SECONDS = 120
RUN_SECONDS = 180


def now() -> datetime:
    return datetime.now(UTC)


def last_version(db: Session, campaign: Campaign) -> CampaignVersion | None:
    return db.scalar(
        select(CampaignVersion)
        .where(
            CampaignVersion.workspace_id == campaign.workspace_id,
            CampaignVersion.campaign_id == campaign.id,
        )
        .order_by(CampaignVersion.number.desc())
        .limit(1)
    )


def track(job: GenerationJob, status: str, stage: str) -> None:
    job.status = status
    job.stage = stage
    job.event_sequence += 1


def fail(db: Session, campaign: Campaign, job: GenerationJob, code: str, message: str) -> None:
    track(job, "FAILED", job.stage)
    job.error_code = code
    job.error_message = message
    campaign.status = "REVIEW_READY" if last_version(db, campaign) else "DRAFT"
    db.add(
        AuditEvent(
            workspace_id=job.workspace_id,
            actor_id=job.actor_id,
            action="generation.failed",
            resource_id=campaign.id,
            trace_id=job.trace_id,
            result=code,
        )
    )


def expire(db: Session, campaign: Campaign, job: GenerationJob) -> bool:
    # PostgreSQL returns UTC-aware timestamps. SQLite fixtures return naive UTC.
    if job.status in ACTIVE and job.expires_at.replace(tzinfo=UTC) <= now():
        fail(
            db, campaign, job, "JOB_EXPIRED", "Generation stopped responding. Try generating again."
        )
        return True
    return False


def locked_job(
    db: Session, job_id: UUID, workspace_id: UUID
) -> tuple[Campaign, GenerationJob] | None:
    campaign_id = db.scalar(
        select(GenerationJob.campaign_id).where(
            GenerationJob.id == job_id,
            GenerationJob.workspace_id == workspace_id,
        )
    )
    if campaign_id is None:
        return None
    campaign = db.scalar(
        select(Campaign)
        .where(
            Campaign.id == campaign_id,
            Campaign.workspace_id == workspace_id,
        )
        .with_for_update()
    )
    if campaign is None:
        return None
    job = db.scalar(
        select(GenerationJob)
        .where(
            GenerationJob.id == job_id,
            GenerationJob.workspace_id == workspace_id,
        )
        .with_for_update()
    )
    return (campaign, job) if job is not None else None


def append_asset_version(
    db: Session,
    asset: Asset,
    content: AssetContent,
    approved_ids: set[UUID],
) -> AssetVersion:
    checks = validate_asset(content, asset.channel, approved_ids)
    values = content.model_dump(mode="json")
    canonical = json.dumps(values, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    asset.revision += 1
    revision = AssetVersion(
        workspace_id=asset.workspace_id,
        asset_id=asset.id,
        number=asset.revision,
        content=values,
        content_hash=hashlib.sha256(canonical.encode()).hexdigest(),
        checks=checks,
    )
    db.add(revision)
    return revision


def record_usage(db: Session, job: GenerationJob, prompt: str, usage: Usage) -> None:
    db.add(
        AgentRun(
            workspace_id=job.workspace_id,
            job_id=job.id,
            prompt_version=prompt,
            model=job.model,
            duration_ms=usage.duration_ms,
            attempts=usage.attempts,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            outcome=usage.outcome,
        )
    )


def execute_generation(job_id: UUID, workspace_id: UUID) -> None:
    settings = get_settings()
    engine = engine_for(settings.database_url)
    with Session(engine) as db:
        locked = locked_job(db, job_id, workspace_id)
        if locked is None:
            return
        campaign, job = locked
        if job.status != "QUEUED":
            return
        if expire(db, campaign, job):
            db.commit()
            return
        track(job, "RUNNING", "planning")
        job.expires_at = now() + timedelta(seconds=RUN_SECONDS)
        stored_context = job.context
        provider, model = job.provider, job.model
        db.commit()

    prompt = "planner-v2"
    usage = Usage()
    try:
        ctx = GenerationContext.model_validate(stored_context)
        gateway = Gateway(settings, FixtureProvider(fixture_outputs(ctx)))
        if (provider, model) != (settings.model_provider, gateway.model):
            raise ModelFailure("MODEL_CHANGED", "The model configuration changed. Generate again.")
        inputs = ctx.model_dump(mode="json")
        plan = asyncio.run(
            gateway.generate(
                Strategy,
                prompt_version=prompt,
                context=planner_input(ctx),
                validate=lambda output: validate_strategy(output, ctx),
                usage=usage,
            )
        )
        with Session(engine) as db:
            locked = locked_job(db, job_id, workspace_id)
            if locked is None or locked[1].status != "RUNNING":
                return
            campaign, job = locked
            if expire(db, campaign, job):
                db.commit()
                return
            record_usage(db, job, prompt, usage)
            track(job, "RUNNING", "creating_assets")
            db.commit()

        prompt = "creator-v2"
        usage = Usage()
        batch = asyncio.run(
            gateway.generate(
                AssetBatch,
                prompt_version=prompt,
                context={
                    "context": inputs,
                    "plan": plan.model_dump(mode="json"),
                    "neutral_copy": sorted(NEUTRAL_COPY),
                },
                validate=lambda output: validate_assets(output, ctx),
                usage=usage,
            )
        )
        with Session(engine) as db:
            locked = locked_job(db, job_id, workspace_id)
            if locked is None or locked[1].status != "RUNNING":
                return
            campaign, job = locked
            if expire(db, campaign, job):
                db.commit()
                return
            record_usage(db, job, prompt, usage)
            previous = last_version(db, campaign)
            version = CampaignVersion(
                workspace_id=workspace_id,
                campaign_id=campaign.id,
                job_id=job.id,
                number=1 if previous is None else previous.number + 1,
                plan=plan.model_dump(mode="json"),
            )
            db.add(version)
            db.flush()
            approved = {claim.id for claim in ctx.claims}
            for draft in batch.assets:
                asset = Asset(
                    workspace_id=workspace_id,
                    campaign_version_id=version.id,
                    persona_id=draft.persona_id,
                    variant=draft.variant,
                    channel=draft.channel,
                    revision=0,
                )
                db.add(asset)
                db.flush()
                append_asset_version(
                    db,
                    asset,
                    AssetContent.model_validate(
                        draft.model_dump(
                            exclude={"persona_id", "variant", "channel"},
                        )
                    ),
                    approved,
                )
            campaign.status = "REVIEW_READY"
            track(job, "SUCCEEDED", "complete")
            db.add(
                AuditEvent(
                    workspace_id=workspace_id,
                    actor_id=job.actor_id,
                    action="campaign.generated",
                    resource_id=campaign.id,
                    version=version.number,
                    trace_id=job.trace_id,
                )
            )
            db.commit()
    except Exception as exc:
        if isinstance(exc, ModelFailure):
            code, message = exc.code, str(exc)
        else:
            log.error("Generation job %s failed in %s (%s)", job_id, prompt, type(exc).__name__)
            code, message = "GENERATION_FAILED", "Generation failed. Try again or check the worker."
        with Session(engine) as db:
            locked = locked_job(db, job_id, workspace_id)
            if locked is None or locked[1].status != "RUNNING":
                return
            campaign, job = locked
            record_usage(db, job, prompt, usage)
            fail(db, campaign, job, code, message)
            db.commit()
