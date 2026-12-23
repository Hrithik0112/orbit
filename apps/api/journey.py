from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from orbit.config import get_settings
from orbit.db.models import Campaign, WorkflowPublication, WorkflowVersion
from orbit.review.policy import canonical_hash
from orbit.review.state import supersede
from orbit.workflow.graph import Graph, NodeKey, local_trial
from orbit.workflow.publication import current_graph, validate_publish
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from apps.api.review import locked_campaign
from apps.api.workspace import Db, Scope, audit, scoped_record

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/campaigns/{campaign_id}/journey")
Coordinate = Annotated[float, Field(ge=-5000, le=5000, allow_inf_nan=False)]


class Position(BaseModel):
    model_config = ConfigDict(extra="forbid")
    x: Coordinate
    y: Coordinate


class PublishInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: Annotated[int, Field(ge=0)]
    graph: Graph
    layout: dict[NodeKey, Position]


class Journey(BaseModel):
    number: int
    graph: Graph
    layout: dict[str, Position]
    history: list[int]


DEFAULT_LAYOUT = {
    "approval": Position(x=0, y=100),
    "landing": Position(x=180, y=100),
    "ads": Position(x=360, y=100),
    "wait": Position(x=540, y=100),
    "email": Position(x=540, y=250),
    "converted": Position(x=360, y=250),
    "crm": Position(x=180, y=330),
    "end": Position(x=0, y=250),
}


@router.get("")
def get_journey(campaign_id: UUID, db: Db, member: Scope, version: int | None = None) -> Journey:
    campaign = scoped_record(db, Campaign, member, campaign_id)
    rows = (
        select(WorkflowPublication, WorkflowVersion)
        .join(
            WorkflowVersion,
            WorkflowPublication.workflow_version_id == WorkflowVersion.id,
        )
        .where(
            WorkflowPublication.campaign_id == campaign.id,
            WorkflowPublication.workspace_id == member.workspace_id,
            WorkflowVersion.workspace_id == member.workspace_id,
        )
        .order_by(WorkflowPublication.number.desc())
    )
    history = list(
        db.scalars(
            select(WorkflowPublication.number)
            .where(
                WorkflowPublication.campaign_id == campaign.id,
                WorkflowPublication.workspace_id == member.workspace_id,
            )
            .order_by(WorkflowPublication.number.desc())
            .limit(30)
        )
    )
    if version != 0:
        if version is not None:
            rows = rows.where(WorkflowPublication.number == version)
        row = db.execute(rows.limit(1)).one_or_none()
        if row:
            publication, workflow = row
            return Journey.model_validate(
                {
                    "number": publication.number,
                    "graph": workflow.graph,
                    "layout": publication.layout,
                    "history": history,
                }
            )
        if version is not None:
            raise HTTPException(404, "Workflow version not found.")
    settings = get_settings()
    return Journey(
        number=0,
        graph=local_trial(settings.workflow_wait_seconds, settings.workflow_conversion_seconds),
        layout=DEFAULT_LAYOUT,
        history=history,
    )


@router.post("", status_code=201)
def publish(
    campaign_id: UUID, payload: PublishInput, request: Request, db: Db, member: Scope
) -> Journey:
    _, campaign = locked_campaign(db, member, campaign_id)
    if campaign.status in {"ACTIVE", "PAUSED", "GENERATING"}:
        raise HTTPException(409, "Wait for the current campaign work to finish before publishing.")
    current = current_graph(db, member.workspace_id, campaign.id)
    number = current[0].number if current else 0
    if payload.expected_version != number:
        raise HTTPException(409, "Another workflow version was published. Reload before editing.")
    if set(payload.layout) != {node.key for node in payload.graph.nodes}:
        raise HTTPException(422, "Supply a layout position for every workflow node.")
    try:
        validate_publish(payload.graph)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    encoded = payload.graph.model_dump(mode="json")
    workflow = WorkflowVersion(
        workspace_id=campaign.workspace_id,
        name=payload.graph.version,
        graph=encoded,
        graph_hash=canonical_hash(encoded),
    )
    db.add(workflow)
    db.flush()
    db.add(
        WorkflowPublication(
            workspace_id=member.workspace_id,
            campaign_id=campaign.id,
            workflow_version_id=workflow.id,
            number=number + 1,
            layout={key: value.model_dump() for key, value in payload.layout.items()},
        )
    )
    supersede(db, campaign, actor_id=member.user_id, trace_id=request.state.trace_id)
    if campaign.status == "APPROVED":
        campaign.status = "REVIEW_READY"
    audit(db, request, member, "workflow.published", workflow.id, number + 1)
    db.commit()
    return get_journey(campaign_id, db, member, number + 1)
