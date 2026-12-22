from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from orbit.db.models import Approval, AuditEvent, Campaign, Workspace


def lock_workspace(db: Session, workspace_id: UUID) -> Workspace:
    """Serialize workspace policy writes with review decisions and launch authorization."""
    return db.scalars(select(Workspace).where(Workspace.id == workspace_id).with_for_update()).one()


def supersede(
    db: Session,
    campaign: Campaign,
    *,
    actor_id: UUID,
    trace_id: str,
) -> None:
    approvals = db.scalars(
        select(Approval).where(
            Approval.workspace_id == campaign.workspace_id,
            Approval.campaign_id == campaign.id,
            Approval.status == "APPROVED",
        )
    ).all()
    for approval in approvals:
        approval.status = "SUPERSEDED"
        approval.superseded_at = datetime.now(UTC)
        db.add(
            AuditEvent(
                workspace_id=campaign.workspace_id,
                actor_id=actor_id,
                action="approval.superseded",
                resource_id=approval.id,
                trace_id=trace_id,
                result="success",
            )
        )
