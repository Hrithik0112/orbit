import asyncio
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from orbit.config import get_settings
from orbit.db.models import (
    Campaign,
    ChannelAction,
    WorkflowEvent,
    WorkflowPublication,
    WorkflowRun,
    WorkflowStep,
)
from orbit.db.session import engine_for
from orbit.review.service import ReviewBlocked
from orbit.workflow.channels import trial_url
from orbit.workflow.engine import (
    MAX_MAIL_ATTEMPTS,
    attempt_for,
    eligible_conversions,
    lock_run,
    require_execution,
)
from orbit.workflow.graph import Graph
from orbit.workflow.state import (
    DUE,
    TERMINAL,
    event,
    graph_for,
    notify,
    now,
    run_recipients,
    schedule,
    transition_terminal,
    utc,
)
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.workspace import Db, Scope, audit, scoped_record

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}")


class EventRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    sequence: int
    kind: str
    step_key: str | None
    detail: str
    created_at: datetime


class StepRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    node_key: str
    status: str
    due_at: datetime | None
    error: str | None


class RunRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    campaign_id: UUID
    launch_id: UUID
    status: str
    created_at: datetime
    error: str | None


class RunDetails(RunRow):
    template: str
    graph: Graph
    layout: dict[str, dict[str, float]] | None
    steps: list[StepRow]
    events: list[EventRow]
    event_cursor: int
    landing_links: list[str]
    uncertain_message_id: str | None


class Reconciliation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Literal["delivered", "not_delivered"]
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


def workflow_steps(db: Session, run: WorkflowRun) -> list[WorkflowStep]:
    return list(
        db.scalars(
            select(WorkflowStep).where(
                WorkflowStep.run_id == run.id,
                WorkflowStep.workspace_id == run.workspace_id,
            )
        )
    )


def event_rows(
    db: Session, run: WorkflowRun, cursor: int, *, recent: bool = False
) -> list[EventRow]:
    order = WorkflowEvent.sequence.desc() if recent else WorkflowEvent.sequence
    rows = db.scalars(
        select(WorkflowEvent)
        .where(
            WorkflowEvent.run_id == run.id,
            WorkflowEvent.workspace_id == run.workspace_id,
            WorkflowEvent.sequence > cursor,
        )
        .order_by(order)
        .limit(50)
    ).all()
    return [EventRow.model_validate(row) for row in (reversed(rows) if recent else rows)]


def uncertain_action(db: Session, run: WorkflowRun) -> ChannelAction | None:
    return db.scalar(
        select(ChannelAction)
        .join(WorkflowStep, ChannelAction.step_id == WorkflowStep.id)
        .where(
            WorkflowStep.run_id == run.id,
            WorkflowStep.workspace_id == run.workspace_id,
            ChannelAction.workspace_id == run.workspace_id,
            ChannelAction.status == "UNCERTAIN",
        )
        .limit(1)
    )


@router.get("/campaigns/{campaign_id}/runs")
def runs(
    campaign_id: UUID,
    db: Db,
    member: Scope,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[RunRow]:
    campaign = scoped_record(db, Campaign, member, campaign_id)
    rows = db.scalars(
        select(WorkflowRun)
        .where(
            WorkflowRun.campaign_id == campaign.id,
            WorkflowRun.workspace_id == member.workspace_id,
        )
        .order_by(WorkflowRun.created_at.desc(), WorkflowRun.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return [RunRow.model_validate(row) for row in rows]


@router.get("/runs/{run_id}")
def run_details(run_id: UUID, db: Db, member: Scope) -> RunDetails:
    run = scoped_record(db, WorkflowRun, member, run_id)
    graph = graph_for(db, run)
    layout = db.scalar(
        select(WorkflowPublication.layout).where(
            WorkflowPublication.workflow_version_id == run.workflow_version_id,
            WorkflowPublication.workspace_id == member.workspace_id,
        )
    )
    by_key = {step.node_key: step for step in workflow_steps(db, run)}
    recent = event_rows(db, run, 0, recent=True)
    action = uncertain_action(db, run)
    return RunDetails(
        **RunRow.model_validate(run).model_dump(),
        template=graph.version,
        graph=graph,
        layout=layout,
        steps=[StepRow.model_validate(by_key[node.key]) for node in graph.nodes],
        events=recent,
        event_cursor=recent[-1].sequence if recent else 0,
        landing_links=[
            trial_url(row.landing_token, get_settings().public_api_port)
            for row in run_recipients(db, run)
            if row.landing_published and run.status not in {"FAILED", "CANCELLED"}
        ],
        uncertain_message_id=action.provider_ref if action else None,
    )


@router.post("/runs/{run_id}/{operation}")
def control_run(
    run_id: UUID,
    operation: Literal["pause", "resume", "cancel"],
    request: Request,
    db: Db,
    member: Scope,
) -> RunRow:
    locked = lock_run(db, run_id, member.workspace_id)
    if locked is None:
        raise HTTPException(404, "Run not found.")
    campaign, run = locked.campaign, locked.run
    if operation == "pause":
        if run.status == "PAUSED":
            return RunRow.model_validate(run)
        if run.status not in {"QUEUED", "RUNNING", "WAITING_EVENT", "WAITING_TIME"}:
            raise HTTPException(409, "This run cannot be paused.")
        run.previous_status = run.status
        run.status = campaign.status = "PAUSED"
        for step in workflow_steps(db, run):
            if step.status in DUE and step.due_at is not None:
                notify(db, step, None)
        event(db, run, "run.paused", "Paused before the next channel action.")
    elif operation == "resume":
        if run.status != "PAUSED":
            raise HTTPException(409, "Only paused runs can resume.")
        campaign.status = "ACTIVE"
        try:
            require_execution(db, locked, get_settings())
        except ReviewBlocked as exc:
            raise HTTPException(409, str(exc)) from exc
        run.status = run.previous_status or "RUNNING"
        run.previous_status = None
        for step in workflow_steps(db, run):
            if step.status in DUE and step.due_at is not None:
                when = max(now(), utc(step.due_at))
                if step.node_key == "converted" and eligible_conversions(db, run, step.deadline_at):
                    when = now()
                notify(db, step, when)
        event(db, run, "run.resumed", "Resumed from the saved workflow state.")
    else:
        if run.status == "CANCELLED":
            return RunRow.model_validate(run)
        if run.status in TERMINAL:
            raise HTTPException(409, "This run has already ended.")
        for step in workflow_steps(db, run):
            if step.status in DUE:
                step.status = "SKIPPED"
                step.due_at = None
                notify(db, step, None)
        transition_terminal(db, campaign, run, "CANCELLED", "Cancelled remaining workflow actions.")
    audit(db, request, member, f"run.{operation}", run.id)
    result = RunRow.model_validate(run)
    db.commit()
    return result


@router.post("/runs/{run_id}/reconcile/email")
def reconcile_email(
    run_id: UUID,
    payload: Reconciliation,
    request: Request,
    db: Db,
    member: Scope,
) -> RunRow:
    locked = lock_run(db, run_id, member.workspace_id)
    if locked is None:
        raise HTTPException(404, "Run not found.")
    run, campaign = locked.run, locked.campaign
    if run.status not in {"REVIEW_REQUIRED", "CANCELLED"}:
        raise HTTPException(409, "No uncertain email is awaiting review.")
    action = uncertain_action(db, run)
    if action is None:
        raise HTTPException(409, "No uncertain email is awaiting review.")
    step = scoped_record(db, WorkflowStep, member, action.step_id)
    attempt = attempt_for(db, action)
    attempt.status = (
        "CONFIRMED_DELIVERED" if payload.outcome == "delivered" else "CONFIRMED_NOT_DELIVERED"
    )
    attempt.detail = payload.note
    action.status = "SUCCEEDED" if payload.outcome == "delivered" else "TRANSIENT"
    if payload.outcome == "delivered":
        event(
            db,
            run,
            "email.test_sent",
            "The operator confirmed the message in Mailpit.",
            step=step,
            source_key=action.action_key,
        )
    event(db, run, "email.reconciled", f"Mailpit outcome confirmed: {payload.outcome}.", step=step)
    step.error = None
    if run.status == "CANCELLED":
        step.status = "SKIPPED"
    elif payload.outcome == "not_delivered" and action.attempts >= MAX_MAIL_ATTEMPTS:
        step.status = "FAILED"
        transition_terminal(
            db, campaign, run, "FAILED", "Mailpit delivery exhausted its retry limit."
        )
    else:
        run.status = "RUNNING"
        run.error = None
        campaign.status = "ACTIVE"
        # The worker rechecks approval immediately before it takes another action.
        schedule(db, run, step, when=now())
    audit(db, request, member, "email.reconciled", action.id, result=payload.outcome)
    result = RunRow.model_validate(run)
    db.commit()
    return result


def read_events(run_id: UUID, workspace_id: UUID, cursor: int) -> tuple[list[EventRow], bool]:
    with Session(engine_for(get_settings().database_url)) as db:
        run = db.scalar(
            select(WorkflowRun).where(
                WorkflowRun.id == run_id,
                WorkflowRun.workspace_id == workspace_id,
            )
        )
        if run is None:
            return [], True
        return event_rows(db, run, cursor), run.status in TERMINAL


@router.get("/runs/{run_id}/stream")
def stream_run(
    run_id: UUID,
    request: Request,
    db: Db,
    member: Scope,
    after: Annotated[int, Query(ge=0)] = 0,
    last_event_id: Annotated[str | None, Header()] = None,
) -> StreamingResponse:
    scoped_record(db, WorkflowRun, member, run_id)
    workspace_id = member.workspace_id
    cursor = after
    if (
        last_event_id
        and last_event_id.isascii()
        and last_event_id.isdigit()
        and len(last_event_id) < 12
    ):
        cursor = max(after, int(last_event_id))
    db.rollback()

    async def frames() -> AsyncIterator[str]:
        previous = cursor
        yield "retry: 1500\n\n"
        for tick in range(25):
            if await request.is_disconnected():
                return
            rows, terminal = await asyncio.to_thread(read_events, run_id, workspace_id, previous)
            for row in rows:
                yield f"id: {row.sequence}\ndata: {row.model_dump_json()}\n\n"
                previous = row.sequence
            if terminal and len(rows) < 50:
                yield "event: finished\ndata: {}\n\n"
                return
            if not rows and tick % 8 == 0:
                yield ": keep-alive\n\n"
            await asyncio.sleep(1)

    return StreamingResponse(
        frames(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
