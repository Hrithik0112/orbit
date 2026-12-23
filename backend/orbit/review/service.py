from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from orbit.agents.contracts import CHANNELS, GenerationContext
from orbit.agents.jobs import last_version
from orbit.db.models import (
    Approval,
    Asset,
    AssetVersion,
    Campaign,
    CampaignVersion,
    Claim,
    Evaluation,
    GenerationJob,
    Persona,
    Product,
    Workspace,
)
from orbit.review.policy import (
    POLICY_VERSION,
    Gate,
    asset_gates,
    banned_terms,
    canonical_hash,
    plan_gates,
)
from orbit.workflow.publication import current_graph


@dataclass(frozen=True)
class Snapshot:
    version: CampaignVersion
    context: GenerationContext
    asset_manifest: list[dict[str, Any]]
    plan_hash: str
    snapshot_hash: str
    gates: list[Gate]
    rubric_input: dict[str, object]

    @property
    def passed(self) -> bool:
        return all(gate.passed for gate in self.gates)


class ReviewBlocked(Exception):
    pass


def read_snapshot(db: Session, workspace: Workspace, campaign: Campaign) -> Snapshot:
    version = last_version(db, campaign)
    if version is None:
        raise ReviewBlocked("Generate a campaign version before evaluating it.")
    job = db.scalars(
        select(GenerationJob).where(
            GenerationJob.id == version.job_id,
            GenerationJob.workspace_id == workspace.id,
        )
    ).one()
    ctx = GenerationContext.model_validate(job.context)
    product = db.scalar(
        select(Product).where(
            Product.id == ctx.product_id,
            Product.workspace_id == workspace.id,
        )
    )
    personas = db.scalars(
        select(Persona).where(
            Persona.id.in_([p.id for p in ctx.personas]),
            Persona.workspace_id == workspace.id,
        )
    ).all()
    live_personas = {p.id: (p.name, p.description) for p in personas}
    product_matches = product is not None and (product.name, product.description) == (
        ctx.product_name,
        ctx.product_description,
    )
    personas_match = live_personas == {p.id: (p.name, p.description) for p in ctx.personas}
    claims = db.scalars(
        select(Claim).where(
            Claim.workspace_id == workspace.id,
            Claim.product_id == ctx.product_id,
            Claim.id.in_([claim.id for claim in ctx.claims]),
            Claim.active.is_(True),
        )
    ).all()
    current_claims = {claim.id: claim.revision for claim in claims}
    checks = plan_gates(ctx, version.plan, campaign.budget_cents, workspace.brand_rules)
    checks.append(
        Gate(
            code="context_revision",
            passed=product_matches and personas_match,
            message="Regenerate the campaign if the selected product or personas changed.",
        )
    )
    checks.append(
        Gate(
            code="campaign_brief",
            passed=(campaign.name, campaign.objective) == (ctx.campaign_name, ctx.objective),
            message="The generated plan must use the current campaign brief.",
        )
    )
    pairs = db.execute(
        select(Asset, AssetVersion)
        .outerjoin(
            AssetVersion,
            and_(
                AssetVersion.asset_id == Asset.id,
                AssetVersion.workspace_id == workspace.id,
                AssetVersion.number == Asset.revision,
            ),
        )
        .where(
            Asset.workspace_id == workspace.id,
            Asset.campaign_version_id == version.id,
        )
        .order_by(Asset.id)
    ).all()
    expected = {(p.id, arm, ch) for p in ctx.personas for arm in ("A", "B") for ch in CHANNELS}
    checks.append(
        Gate(
            code="asset_coverage",
            passed=len(pairs) == len(expected)
            and all(rev is not None for _, rev in pairs)
            and {(a.persona_id, a.variant, a.channel) for a, _ in pairs} == expected,
            message="The version must have one current asset per persona, variant, and channel.",
        )
    )
    terms = banned_terms(workspace.brand_rules)
    names = {p.id: p.name for p in ctx.personas}
    manifest: list[dict[str, Any]] = []
    rubric_assets = []
    for asset, revision in pairs:
        if revision is None:
            continue
        manifest.append(
            {
                "asset_id": str(asset.id),
                "asset_version_id": str(revision.id),
                "revision": revision.number,
                "content_hash": revision.content_hash,
                "persona_id": str(asset.persona_id),
                "variant": asset.variant,
                "channel": asset.channel,
            }
        )
        checks.extend(
            asset_gates(
                asset_id=asset.id,
                revision_id=revision.id,
                stored_hash=revision.content_hash,
                raw=revision.content,
                channel=asset.channel,
                persona_name=names.get(asset.persona_id, ""),
                context=ctx,
                current_claims=current_claims,
                terms=terms,
            )
        )
        rubric_assets.append(
            {
                "persona": names.get(asset.persona_id, ""),
                "channel": asset.channel,
                "variant": asset.variant,
                **revision.content,
            }
        )

    plan_hash = canonical_hash(version.plan)
    published = current_graph(db, workspace.id, campaign.id)
    digest = canonical_hash(
        {
            "version_id": str(version.id),
            "plan_hash": plan_hash,
            "asset_manifest": manifest,
            "policy": POLICY_VERSION,
            **(
                {"workflow_version": str(published[1].id), "workflow_hash": published[1].graph_hash}
                if published
                else {}
            ),
            "budget": campaign.budget_cents,
            "brand_rules": workspace.brand_rules,
            "policy_revision": workspace.policy_revision,
            "campaign": [campaign.name, campaign.objective],
            "live_claim_revisions": {
                str(key): revision for key, revision in current_claims.items()
            },
            "live_product": [product.name, product.description, product.updated_at.isoformat()]
            if product
            else None,
            "live_personas": {
                str(p.id): [p.name, p.description, p.updated_at.isoformat()] for p in personas
            },
        }
    )
    return Snapshot(
        version,
        ctx,
        manifest,
        plan_hash,
        digest,
        checks,
        {
            "brand_rules": workspace.brand_rules,
            "context": ctx.model_dump(mode="json"),
            "plan": version.plan,
            "assets": rubric_assets,
        },
    )


def check_fresh(snapshot: Snapshot, evaluation: Evaluation) -> bool:
    return (
        evaluation.campaign_version_id == snapshot.version.id
        and evaluation.snapshot_hash == snapshot.snapshot_hash
        and evaluation.policy_version == POLICY_VERSION
        and evaluation.plan_hash == snapshot.plan_hash
        and evaluation.asset_manifest == snapshot.asset_manifest
    )


def authorize_execution(
    db: Session,
    workspace: Workspace,
    campaign: Campaign,
    *,
    approval_id: UUID,
    simulation_mode: bool,
) -> Snapshot:
    """Call with the workspace and campaign locks held in the execution transaction."""
    if not simulation_mode:
        raise ReviewBlocked("Only simulated launches are supported.")
    if campaign.status not in {"APPROVED", "ACTIVE", "PAUSED", "COMPLETED", "CANCELLED", "FAILED"}:
        raise ReviewBlocked("Approve the current campaign snapshot before launching.")
    approval = db.scalar(
        select(Approval).where(
            Approval.id == approval_id,
            Approval.workspace_id == workspace.id,
            Approval.campaign_id == campaign.id,
            Approval.verdict == "APPROVED",
            Approval.status == "APPROVED",
        )
    )
    if approval is None:
        raise ReviewBlocked("A current approval for this campaign is required.")
    snapshot = read_snapshot(db, workspace, campaign)
    evaluation = db.scalar(
        select(Evaluation).where(
            Evaluation.id == approval.evaluation_id,
            Evaluation.workspace_id == workspace.id,
        )
    )
    if (
        evaluation is None
        or not evaluation.passed
        or not check_fresh(snapshot, evaluation)
        or approval.snapshot_hash != snapshot.snapshot_hash
    ):
        raise ReviewBlocked(
            "The approved snapshot changed. Evaluate and approve the current version."
        )
    if not snapshot.passed:
        raise ReviewBlocked("A hard evaluation gate failed. Fix the issues before launching.")
    return snapshot
