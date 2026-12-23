from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import JSON, DateTime, ForeignKey, ForeignKeyConstraint, UniqueConstraint, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Record:
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Workspace(Record, Base):
    __tablename__ = "workspaces"
    name: Mapped[str]
    brand_rules: Mapped[str]
    policy_revision: Mapped[int] = mapped_column(server_default="1")


class LocalUser(Record, Base):
    __tablename__ = "local_users"
    name: Mapped[str]


class Membership(Record, Base):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id"),)
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"), index=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("local_users.id"))
    token_digest: Mapped[str] = mapped_column(unique=True)
    role: Mapped[str] = mapped_column(default="owner")


class ScopedRecord(Record):
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"), index=True)


class Product(ScopedRecord, Base):
    __tablename__ = "products"
    __table_args__ = (UniqueConstraint("workspace_id", "id"),)
    name: Mapped[str]
    description: Mapped[str]


class Persona(ScopedRecord, Base):
    __tablename__ = "personas"
    name: Mapped[str]
    description: Mapped[str]


class Claim(ScopedRecord, Base):
    __tablename__ = "approved_claims"
    __table_args__ = (
        ForeignKeyConstraint(
            ["workspace_id", "product_id"], ["products.workspace_id", "products.id"]
        ),
    )
    product_id: Mapped[UUID] = mapped_column(index=True)
    statement: Mapped[str]
    source: Mapped[str]
    active: Mapped[bool]
    revision: Mapped[int] = mapped_column(default=1)


class Contact(ScopedRecord, Base):
    __tablename__ = "contacts"
    __table_args__ = (UniqueConstraint("workspace_id", "email"),)
    name: Mapped[str]
    email: Mapped[str]
    segment: Mapped[str]
    synthetic: Mapped[bool] = mapped_column(default=True)


class Campaign(ScopedRecord, Base):
    __tablename__ = "campaigns"
    name: Mapped[str]
    objective: Mapped[str]
    budget_cents: Mapped[int]
    status: Mapped[str] = mapped_column(default="DRAFT", index=True)


class AuditEvent(ScopedRecord, Base):
    __tablename__ = "audit_events"
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("local_users.id"))
    action: Mapped[str]
    resource_id: Mapped[UUID]
    version: Mapped[int | None]
    trace_id: Mapped[str]
    result: Mapped[str] = mapped_column(default="success")


class GenerationJob(ScopedRecord, Base):
    __tablename__ = "generation_jobs"
    campaign_id: Mapped[UUID] = mapped_column(ForeignKey("campaigns.id"), index=True)
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("local_users.id"))
    trace_id: Mapped[str]
    status: Mapped[str]
    stage: Mapped[str]
    event_sequence: Mapped[int]
    context: Mapped[dict[str, Any]] = mapped_column(JSON)
    provider: Mapped[str]
    model: Mapped[str]
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None]
    error_message: Mapped[str | None]


class CampaignVersion(ScopedRecord, Base):
    __tablename__ = "campaign_versions"
    __table_args__ = (UniqueConstraint("campaign_id", "number"),)
    campaign_id: Mapped[UUID] = mapped_column(ForeignKey("campaigns.id"), index=True)
    job_id: Mapped[UUID] = mapped_column(ForeignKey("generation_jobs.id"), unique=True)
    number: Mapped[int]
    plan: Mapped[dict[str, Any]] = mapped_column(JSON)


class Asset(ScopedRecord, Base):
    __tablename__ = "assets"
    __table_args__ = (UniqueConstraint("campaign_version_id", "persona_id", "variant", "channel"),)
    campaign_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("campaign_versions.id"), index=True
    )
    persona_id: Mapped[UUID]
    variant: Mapped[str]
    channel: Mapped[str]
    revision: Mapped[int]


class AssetVersion(ScopedRecord, Base):
    __tablename__ = "asset_versions"
    __table_args__ = (UniqueConstraint("asset_id", "number"),)
    asset_id: Mapped[UUID] = mapped_column(ForeignKey("assets.id"), index=True)
    number: Mapped[int]
    content: Mapped[dict[str, Any]] = mapped_column(JSON)
    content_hash: Mapped[str]
    checks: Mapped[list[str]] = mapped_column(JSON)


class AgentRun(ScopedRecord, Base):
    __tablename__ = "agent_runs"
    __table_args__ = (UniqueConstraint("job_id", "prompt_version"),)
    job_id: Mapped[UUID] = mapped_column(ForeignKey("generation_jobs.id"), index=True)
    prompt_version: Mapped[str]
    model: Mapped[str]
    duration_ms: Mapped[int]
    attempts: Mapped[int]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    outcome: Mapped[str]


class Evaluation(ScopedRecord, Base):
    __tablename__ = "evaluations"
    campaign_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("campaign_versions.id"), index=True
    )
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("local_users.id"))
    trace_id: Mapped[str]
    policy_version: Mapped[str]
    plan_hash: Mapped[str]
    snapshot_hash: Mapped[str] = mapped_column(index=True)
    asset_manifest: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    passed: Mapped[bool]
    gates: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    rubric: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class Approval(ScopedRecord, Base):
    __tablename__ = "approvals"
    campaign_id: Mapped[UUID] = mapped_column(ForeignKey("campaigns.id"), index=True)
    evaluation_id: Mapped[UUID] = mapped_column(ForeignKey("evaluations.id"), unique=True)
    reviewer_id: Mapped[UUID] = mapped_column(ForeignKey("local_users.id"))
    trace_id: Mapped[str]
    snapshot_hash: Mapped[str]
    verdict: Mapped[str]
    status: Mapped[str]
    reason: Mapped[str]
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LaunchRequest(ScopedRecord, Base):
    __tablename__ = "launch_requests"
    __table_args__ = (UniqueConstraint("campaign_id", "idempotency_key"),)
    campaign_id: Mapped[UUID] = mapped_column(ForeignKey("campaigns.id"), index=True)
    approval_id: Mapped[UUID] = mapped_column(ForeignKey("approvals.id"))
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("local_users.id"))
    trace_id: Mapped[str]
    idempotency_key: Mapped[str]
    traceparent: Mapped[str | None]
    snapshot_hash: Mapped[str]


class WorkflowVersion(ScopedRecord, Base):
    __tablename__ = "workflow_versions"
    name: Mapped[str]
    graph: Mapped[dict[str, Any]] = mapped_column(JSON)
    graph_hash: Mapped[str]


class WorkflowRun(ScopedRecord, Base):
    __tablename__ = "workflow_runs"
    campaign_id: Mapped[UUID] = mapped_column(ForeignKey("campaigns.id"), index=True)
    campaign_version_id: Mapped[UUID] = mapped_column(ForeignKey("campaign_versions.id"))
    launch_id: Mapped[UUID] = mapped_column(ForeignKey("launch_requests.id"), unique=True)
    workflow_version_id: Mapped[UUID] = mapped_column(ForeignKey("workflow_versions.id"))
    status: Mapped[str]
    previous_status: Mapped[str | None]
    event_cursor: Mapped[int]
    error: Mapped[str | None]


class WorkflowStep(ScopedRecord, Base):
    __tablename__ = "workflow_steps"
    __table_args__ = (UniqueConstraint("run_id", "node_key"),)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("workflow_runs.id"), index=True)
    node_key: Mapped[str]
    status: Mapped[str]
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    lease_id: Mapped[UUID | None]
    error: Mapped[str | None]


class WorkflowOutbox(ScopedRecord, Base):
    __tablename__ = "workflow_outbox"
    step_id: Mapped[UUID] = mapped_column(ForeignKey("workflow_steps.id"), unique=True)
    available_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    publish_attempts: Mapped[int]
    last_published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RunRecipient(ScopedRecord, Base):
    __tablename__ = "run_recipients"
    __table_args__ = (UniqueConstraint("run_id", "contact_id"),)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("workflow_runs.id"), index=True)
    contact_id: Mapped[UUID] = mapped_column(ForeignKey("contacts.id"))
    persona_id: Mapped[UUID]
    variant: Mapped[str]
    landing_token: Mapped[UUID] = mapped_column(default=uuid4, unique=True)
    email_version_id: Mapped[UUID] = mapped_column(ForeignKey("asset_versions.id"))
    landing_version_id: Mapped[UUID] = mapped_column(ForeignKey("asset_versions.id"))
    ad_version_id: Mapped[UUID] = mapped_column(ForeignKey("asset_versions.id"))
    landing_published: Mapped[bool]
    converted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ChannelAction(ScopedRecord, Base):
    __tablename__ = "channel_actions"
    step_id: Mapped[UUID] = mapped_column(ForeignKey("workflow_steps.id"), index=True)
    recipient_id: Mapped[UUID] = mapped_column(ForeignKey("run_recipients.id"))
    action_key: Mapped[str] = mapped_column(unique=True)
    channel: Mapped[str]
    status: Mapped[str]
    attempts: Mapped[int]
    provider_ref: Mapped[str | None]


class ActionAttempt(ScopedRecord, Base):
    __tablename__ = "action_attempts"
    __table_args__ = (UniqueConstraint("action_id", "number"),)
    action_id: Mapped[UUID] = mapped_column(ForeignKey("channel_actions.id"), index=True)
    number: Mapped[int]
    status: Mapped[str]
    detail: Mapped[str | None]


class WorkflowEvent(ScopedRecord, Base):
    __tablename__ = "workflow_events"
    __table_args__ = (
        UniqueConstraint("run_id", "sequence"),
        UniqueConstraint("run_id", "source_key"),
    )
    run_id: Mapped[UUID] = mapped_column(ForeignKey("workflow_runs.id"), index=True)
    sequence: Mapped[int]
    kind: Mapped[str]
    step_key: Mapped[str | None]
    source_key: Mapped[str | None]
    recipient_id: Mapped[UUID | None] = mapped_column(ForeignKey("run_recipients.id"))
    detail: Mapped[str]


class Experiment(ScopedRecord, Base):
    __tablename__ = "experiments"
    __table_args__ = (UniqueConstraint("campaign_version_id", "provenance", "snapshot_hash"),)
    campaign_id: Mapped[UUID] = mapped_column(ForeignKey("campaigns.id"), index=True)
    campaign_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("campaign_versions.id"), index=True
    )
    provenance: Mapped[str]
    snapshot_hash: Mapped[str]
    metric: Mapped[str]
    hypothesis: Mapped[str]
    salt: Mapped[str]
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    min_per_arm: Mapped[int]
    allocations: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    configuration: Mapped[dict[str, Any]] = mapped_column(JSON)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    final_summary: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class ExperimentAssignment(ScopedRecord, Base):
    __tablename__ = "experiment_assignments"
    __table_args__ = (UniqueConstraint("experiment_id", "contact_id"),)
    experiment_id: Mapped[UUID] = mapped_column(ForeignKey("experiments.id"), index=True)
    contact_id: Mapped[UUID] = mapped_column(ForeignKey("contacts.id"))
    persona_id: Mapped[UUID]
    segment: Mapped[str]
    variant: Mapped[str]


class EngagementEvent(ScopedRecord, Base):
    __tablename__ = "engagement_events"
    __table_args__ = (
        UniqueConstraint("experiment_id", "source_key"),
        UniqueConstraint("assignment_id", "kind"),
    )
    experiment_id: Mapped[UUID] = mapped_column(ForeignKey("experiments.id"), index=True)
    assignment_id: Mapped[UUID] = mapped_column(ForeignKey("experiment_assignments.id"), index=True)
    run_id: Mapped[UUID | None] = mapped_column(ForeignKey("workflow_runs.id"))
    source_key: Mapped[str]
    kind: Mapped[str]
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class AllocationProposal(ScopedRecord, Base):
    __tablename__ = "allocation_proposals"
    __table_args__ = (UniqueConstraint("experiment_id", "base_snapshot_hash", "evidence_hash"),)
    experiment_id: Mapped[UUID] = mapped_column(ForeignKey("experiments.id"), index=True)
    campaign_id: Mapped[UUID] = mapped_column(ForeignKey("campaigns.id"), index=True)
    base_version_id: Mapped[UUID] = mapped_column(ForeignKey("campaign_versions.id"))
    base_snapshot_hash: Mapped[str]
    evidence_hash: Mapped[str]
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON)
    change: Mapped[dict[str, Any]] = mapped_column(JSON)
    status: Mapped[str]
    reviewer_id: Mapped[UUID | None] = mapped_column(ForeignKey("local_users.id"))
    decision_note: Mapped[str | None]
    decision_hash: Mapped[str | None]
    applied_version_id: Mapped[UUID | None] = mapped_column(ForeignKey("campaign_versions.id"))


class CampaignInsight(ScopedRecord, Base):
    __tablename__ = "campaign_insights"
    proposal_id: Mapped[UUID] = mapped_column(ForeignKey("allocation_proposals.id"), unique=True)
    before_experiment_id: Mapped[UUID] = mapped_column(ForeignKey("experiments.id"))
    after_experiment_id: Mapped[UUID] = mapped_column(ForeignKey("experiments.id"))
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON)
    limitations: Mapped[str]


class ExperimentRun(ScopedRecord, Base):
    __tablename__ = "experiment_runs"
    experiment_id: Mapped[UUID] = mapped_column(ForeignKey("experiments.id"), index=True)
    run_id: Mapped[UUID] = mapped_column(ForeignKey("workflow_runs.id"), unique=True)


class WorkflowPublication(ScopedRecord, Base):
    __tablename__ = "workflow_publications"
    __table_args__ = (UniqueConstraint("campaign_id", "number"),)
    campaign_id: Mapped[UUID] = mapped_column(ForeignKey("campaigns.id"), index=True)
    workflow_version_id: Mapped[UUID] = mapped_column(
        ForeignKey("workflow_versions.id"), unique=True
    )
    number: Mapped[int]
    layout: Mapped[dict[str, Any]] = mapped_column(JSON)


class RetrievalDocument(ScopedRecord, Base):
    __tablename__ = "retrieval_documents"
    __table_args__ = (UniqueConstraint("workspace_id", "kind", "source_id"),)
    kind: Mapped[str]
    source_id: Mapped[UUID]
    title: Mapped[str]
    body: Mapped[str]
    embedding: Mapped[str]
