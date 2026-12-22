from dataclasses import dataclass
from datetime import datetime, timedelta
from random import uniform
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from orbit.agents.contracts import AssetContent
from orbit.config import Settings, get_settings
from orbit.db.models import (
    ActionAttempt,
    AssetVersion,
    Campaign,
    ChannelAction,
    Contact,
    LaunchRequest,
    RunRecipient,
    WorkflowRun,
    WorkflowStep,
    Workspace,
)
from orbit.db.session import engine_for
from orbit.review.service import ReviewBlocked, authorize_execution
from orbit.review.state import lock_workspace
from orbit.workflow.channels import Mail, MailResult, message_id, send_mail, test_recipient
from orbit.workflow.graph import Node
from orbit.workflow.state import (
    DUE,
    STOPPED,
    TERMINAL,
    action_key,
    complete,
    event,
    graph_for,
    notify,
    now,
    run_recipients,
    schedule,
    step_for,
    transition_terminal,
    utc,
)

LEASE_SECONDS = 45
MAX_MAIL_ATTEMPTS = 3


@dataclass(frozen=True)
class LockedRun:
    workspace: Workspace
    campaign: Campaign
    run: WorkflowRun


@dataclass(frozen=True)
class PendingMail:
    mail: Mail
    action_id: UUID
    attempt_id: UUID
    lease_id: UUID


def lock_run(db: Session, run_id: UUID, workspace_id: UUID) -> LockedRun | None:
    campaign_id = db.scalar(
        select(WorkflowRun.campaign_id).where(
            WorkflowRun.id == run_id,
            WorkflowRun.workspace_id == workspace_id,
        )
    )
    if campaign_id is None:
        return None
    workspace = lock_workspace(db, workspace_id)
    campaign = db.scalar(
        select(Campaign)
        .where(
            Campaign.id == campaign_id,
            Campaign.workspace_id == workspace_id,
        )
        .with_for_update()
    )
    run = db.scalar(
        select(WorkflowRun)
        .where(
            WorkflowRun.id == run_id,
            WorkflowRun.workspace_id == workspace_id,
        )
        .with_for_update()
    )
    return LockedRun(workspace, campaign, run) if campaign is not None and run is not None else None


def step_and_run(db: Session, step_id: UUID) -> tuple[LockedRun, WorkflowStep] | None:
    identity = db.execute(
        select(WorkflowStep.workspace_id, WorkflowStep.run_id).where(
            WorkflowStep.id == step_id,
        )
    ).one_or_none()
    if identity is None:
        return None
    locked = lock_run(db, identity.run_id, identity.workspace_id)
    if locked is None:
        return None
    step = db.get(WorkflowStep, step_id, populate_existing=True)
    return (locked, step) if step is not None else None


def require_execution(db: Session, locked: LockedRun, settings: Settings) -> None:
    run = locked.run
    launch = db.scalar(
        select(LaunchRequest).where(
            LaunchRequest.id == run.launch_id,
            LaunchRequest.workspace_id == run.workspace_id,
            LaunchRequest.campaign_id == run.campaign_id,
        )
    )
    if launch is None:
        raise ReviewBlocked("Launch authorization is missing.")
    snapshot = authorize_execution(
        db,
        locked.workspace,
        locked.campaign,
        approval_id=launch.approval_id,
        simulation_mode=settings.simulation_mode,
    )
    if (
        snapshot.version.id != run.campaign_version_id
        or snapshot.snapshot_hash != launch.snapshot_hash
    ):
        raise ReviewBlocked("The approved content changed after this run was queued.")


def end_claim(step: WorkflowStep) -> None:
    step.lease_until = step.due_at = None
    step.lease_id = None


def fail_step(db: Session, locked: LockedRun, step: WorkflowStep, reason: str) -> None:
    step.status = "FAILED"
    step.error = reason
    end_claim(step)
    notify(db, step, None)
    event(db, locked.run, "step.failed", reason, step=step)
    if locked.run.status not in TERMINAL:
        transition_terminal(db, locked.campaign, locked.run, "FAILED", reason)


def approval_gate(db: Session, locked: LockedRun, step: WorkflowStep, settings: Settings) -> bool:
    try:
        require_execution(db, locked, settings)
    except ReviewBlocked as exc:
        fail_step(db, locked, step, str(exc))
        return False
    return True


def eligible_conversions(
    db: Session,
    run: WorkflowRun,
    deadline: datetime | None,
) -> list[RunRecipient]:
    return [
        recipient
        for recipient in run_recipients(db, run)
        if recipient.converted_at is not None
        and (deadline is None or utc(recipient.converted_at) <= utc(deadline))
    ]


def get_action(
    db: Session,
    run: WorkflowRun,
    step: WorkflowStep,
    recipient: RunRecipient,
    channel: str,
) -> ChannelAction:
    key = action_key(run, step, recipient.id)
    existing = db.scalar(
        select(ChannelAction).where(
            ChannelAction.workspace_id == run.workspace_id,
            ChannelAction.action_key == key,
        )
    )
    if existing is not None:
        return existing
    action = ChannelAction(
        workspace_id=run.workspace_id,
        step_id=step.id,
        recipient_id=recipient.id,
        action_key=key,
        channel=channel,
        status="PENDING",
        attempts=0,
    )
    db.add(action)
    db.flush()
    return action


def open_attempt(db: Session, action: ChannelAction) -> ActionAttempt:
    action.attempts += 1
    action.status = "STARTED"
    attempt = ActionAttempt(
        workspace_id=action.workspace_id,
        action_id=action.id,
        number=action.attempts,
        status="STARTED",
    )
    db.add(attempt)
    db.flush()
    return attempt


def finish_attempt(action: ChannelAction, attempt: ActionAttempt, result: MailResult) -> None:
    action.status = attempt.status = result.status
    attempt.detail = result.detail


def local_effects(db: Session, run: WorkflowRun, step: WorkflowStep) -> None:
    if step.node_key == "crm":
        recipients = eligible_conversions(db, run, step_for(db, run, "converted").deadline_at)
    else:
        recipients = run_recipients(db, run)

    kinds = {
        "landing": "landing.published",
        "ads": "ad.simulated_impression",
        "crm": "crm.simulated_lead",
    }
    for recipient in recipients:
        action = get_action(db, run, step, recipient, step.node_key)
        if action.status == "SUCCEEDED":
            continue
        attempt = open_attempt(db, action)
        if step.node_key == "landing":
            recipient.landing_published = True
        action.provider_ref = f"simulated:{action.id}"
        outcome = f"{step.node_key.capitalize()} simulation recorded."
        finish_attempt(action, attempt, MailResult("SUCCEEDED", outcome))
        event(
            db,
            run,
            kinds[step.node_key],
            outcome,
            step=step,
            recipient=recipient,
            source_key=action.action_key,
        )


def mail_review(
    db: Session,
    locked: LockedRun,
    step: WorkflowStep,
    action: ChannelAction,
    attempt: ActionAttempt,
    detail: str,
) -> None:
    finish_attempt(action, attempt, MailResult("UNCERTAIN", detail))
    step.status = "REVIEW_REQUIRED"
    step.error = detail
    end_claim(step)
    notify(db, step, None)
    if locked.run.status not in TERMINAL:
        locked.run.status = "REVIEW_REQUIRED"
        locked.run.error = detail
        locked.campaign.status = "PAUSED"
    event(db, locked.run, "email.uncertain", detail, step=step)


def attempt_for(db: Session, action: ChannelAction) -> ActionAttempt:
    return db.scalars(
        select(ActionAttempt).where(
            ActionAttempt.workspace_id == action.workspace_id,
            ActionAttempt.action_id == action.id,
            ActionAttempt.number == action.attempts,
        )
    ).one()


def recover_expired(db: Session, locked: LockedRun, step: WorkflowStep) -> None:
    if step.status != "RUNNING" or step.lease_until is None or utc(step.lease_until) > now():
        return
    action = db.scalar(
        select(ChannelAction)
        .where(
            ChannelAction.step_id == step.id,
            ChannelAction.workspace_id == step.workspace_id,
            ChannelAction.status == "STARTED",
        )
        .limit(1)
    )
    if action is not None and action.channel == "email":
        mail_review(
            db,
            locked,
            step,
            action,
            attempt_for(db, action),
            "The worker stopped during SMTP delivery. Check Mailpit before retrying.",
        )
    elif locked.run.status in TERMINAL:
        step.status = "SKIPPED"
        end_claim(step)
    else:
        event(db, locked.run, "step.recovered", "Recovered an expired worker lease.", step=step)
        schedule(db, locked.run, step, when=now())


def prepare_mail(
    db: Session,
    locked: LockedRun,
    step: WorkflowStep,
    node: Node,
) -> PendingMail | None:
    run = locked.run
    for recipient in run_recipients(db, run):
        action = get_action(db, run, step, recipient, "email")
        if action.status == "SUCCEEDED":
            continue
        if action.status in {"STARTED", "UNCERTAIN", "FAILED"}:
            fail_step(db, locked, step, "An earlier email attempt needs operator review.")
            return None
        if action.attempts >= MAX_MAIL_ATTEMPTS:
            fail_step(db, locked, step, "Mailpit delivery exhausted its retry limit.")
            return None
        contact = db.scalar(
            select(Contact).where(
                Contact.id == recipient.contact_id,
                Contact.workspace_id == run.workspace_id,
            )
        )
        content = db.scalar(
            select(AssetVersion).where(
                AssetVersion.id == recipient.email_version_id,
                AssetVersion.workspace_id == run.workspace_id,
            )
        )
        if (
            contact is None
            or not contact.synthetic
            or not test_recipient(contact.email)
            or content is None
        ):
            fail_step(
                db,
                locked,
                step,
                "A recipient or approved email is outside the local simulation policy.",
            )
            return None
        parsed = AssetContent.model_validate(content.content)
        attempt = open_attempt(db, action)
        action.provider_ref = message_id(action.action_key)
        lease_id = uuid4()
        step.lease_id = lease_id
        step.lease_until = now() + timedelta(seconds=LEASE_SECONDS)
        step.status = "RUNNING"
        step.due_at = None
        notify(db, step, None)
        event(
            db,
            run,
            "email.started",
            "Sending a synthetic test message to Mailpit.",
            step=step,
            recipient=recipient,
        )
        return PendingMail(
            Mail(
                contact.email,
                parsed.headline,
                parsed.body,
                parsed.cta,
                recipient.landing_token,
                action.provider_ref,
            ),
            action.id,
            attempt.id,
            lease_id,
        )
    complete(db, run, step, node, detail="All selected test emails are recorded.")
    return None


def settle_mail(
    db: Session,
    locked: LockedRun,
    step: WorkflowStep,
    pending: PendingMail,
    result: MailResult,
) -> None:
    if step.lease_id != pending.lease_id:
        return
    action = db.get(ChannelAction, pending.action_id)
    attempt = db.get(ActionAttempt, pending.attempt_id)
    if action is None or attempt is None or attempt.status != "STARTED":
        return
    if result.status == "UNCERTAIN":
        mail_review(db, locked, step, action, attempt, result.detail)
        return

    run = locked.run
    finish_attempt(action, attempt, result)
    end_claim(step)
    if result.status == "SUCCEEDED":
        recipient = db.get(RunRecipient, action.recipient_id)
        event(
            db,
            run,
            "email.test_sent",
            result.detail,
            step=step,
            recipient=recipient,
            source_key=action.action_key,
        )
        if run.status in TERMINAL:
            step.status = "SKIPPED"
        else:
            schedule(db, run, step, when=now())
    elif run.status in TERMINAL:
        step.status = "SKIPPED"
        event(db, run, "email.stopped", result.detail, step=step)
    elif result.status == "TRANSIENT" and action.attempts < MAX_MAIL_ATTEMPTS:
        delay = timedelta(seconds=2**action.attempts + uniform(0, 1))
        step.error = result.detail
        schedule(db, run, step, when=now() + delay, status="RETRY_WAIT")
        event(db, run, "step.retry_wait", result.detail, step=step)
    else:
        fail_step(db, locked, step, result.detail)


def advance(db: Session, locked: LockedRun, step: WorkflowStep, node: Node) -> None:
    run = locked.run
    started = now()
    if node.key == "wait" and step.status != "WAITING":
        run.status = "WAITING_TIME"
        schedule(
            db, run, step, when=started + timedelta(seconds=node.seconds or 1), status="WAITING"
        )
        event(db, run, "step.waiting", "Waiting for the persisted delivery timer.", step=step)
        return

    if node.key == "converted":
        deadline = step.deadline_at or started + timedelta(seconds=node.seconds or 1)
        step.deadline_at = deadline
        converted = bool(eligible_conversions(db, run, deadline))
        if not converted and utc(deadline) > started:
            run.status = "WAITING_EVENT"
            schedule(db, run, step, when=deadline, status="WAITING")
            event(db, run, "step.waiting", "Waiting for a local trial submission.", step=step)
            return
        step.deadline_at = min(utc(deadline), started)
        run.status = "RUNNING"
        complete(
            db,
            run,
            step,
            node,
            branch=converted,
            detail=(
                "A test conversion was received." if converted else "The conversion window closed."
            ),
        )
        return

    run.status = "RUNNING"
    if node.key in {"landing", "ads", "crm"}:
        local_effects(db, run, step)
    complete(db, run, step, node)
    if node.key == "end":
        for pending in db.scalars(
            select(WorkflowStep).where(
                WorkflowStep.run_id == run.id,
                WorkflowStep.workspace_id == run.workspace_id,
                WorkflowStep.status == "PENDING",
            )
        ):
            pending.status = "SKIPPED"
        transition_terminal(db, locked.campaign, run, "SUCCEEDED", "Simulation run completed.")


def claim_and_advance(db: Session, step_id: UUID, settings: Settings) -> PendingMail | None:
    loaded = step_and_run(db, step_id)
    if loaded is None:
        return None
    locked, step = loaded
    run = locked.run
    if step.status == "RUNNING":
        recover_expired(db, locked, step)
        return None
    if run.status in STOPPED or step.status not in DUE or step.due_at is None:
        return None
    if utc(step.due_at) > now() and not (
        step.node_key == "converted"
        and step.status == "WAITING"
        and eligible_conversions(db, run, step.deadline_at)
    ):
        return None
    try:
        node = graph_for(db, run).node(step.node_key)
    except (ValueError, StopIteration):
        fail_step(db, locked, step, "The saved workflow graph is invalid.")
        return None
    if not approval_gate(db, locked, step, settings):
        return None
    notify(db, step, None)
    if node.key == "email":
        run.status = "RUNNING"
        return prepare_mail(db, locked, step, node)
    advance(db, locked, step, node)
    return None


def execute_step(step_id: UUID) -> None:
    settings = get_settings()
    engine = engine_for(settings.database_url)
    with Session(engine) as db:
        pending = claim_and_advance(db, step_id, settings)
        db.commit()
    if pending is None:
        return
    result = send_mail(settings, pending.mail)
    with Session(engine) as db:
        loaded = step_and_run(db, step_id)
        if loaded is not None:
            locked, step = loaded
            settle_mail(db, locked, step, pending, result)
            db.commit()
