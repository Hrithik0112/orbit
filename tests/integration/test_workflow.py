from datetime import timedelta
from uuid import UUID

from orbit.config import get_settings
from orbit.db.models import ActionAttempt, ChannelAction, WorkflowOutbox, WorkflowStep
from orbit.db.session import engine_for
from orbit.workflow.channels import MailResult
from orbit.workflow.dispatcher import dispatch_one, sweep
from orbit.workflow.engine import claim_and_advance, execute_step
from orbit.workflow.state import now
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from test_review import decide, evaluate, launch
from test_review import draft as draft


def engine():
    return engine_for(get_settings().database_url)


def begin(client, draft):
    path, campaign, headers, version = draft
    approval = decide(
        client, campaign, headers, evaluate(client, campaign, headers, version)
    ).json()
    response = launch(client, campaign, headers, approval["id"])
    assert response.status_code == 202, response.text
    run_id = response.json()["run_id"]
    return f"{path}/runs/{run_id}", headers, UUID(run_id)


def flush_signals():
    seen = []
    for _ in range(25):
        signals = []
        with Session(engine()) as db:
            if not dispatch_one(db, signals.append):
                break
            db.commit()
        execute_step(signals[0])
        # Redeliver the same broker notification. Already completed effects stay unique.
        execute_step(signals[0])
        seen.append(signals[0])
    return seen


def expiry(run_id, key):
    with Session(engine()) as db:
        step = db.scalars(
            select(WorkflowStep).where(
                WorkflowStep.run_id == run_id,
                WorkflowStep.node_key == key,
            )
        ).one()
        due = now() - timedelta(seconds=1)
        step.due_at = due
        signal = db.scalars(select(WorkflowOutbox).where(WorkflowOutbox.step_id == step.id)).one()
        signal.available_at = due
        db.commit()
        return step.id


def test_persisted_wait_pause_conversion_and_duplicate_actions(client, draft, monkeypatch):
    sent = []

    def mail(_, message):
        sent.append(message)
        return MailResult("SUCCEEDED", "Test SMTP accepted.")

    monkeypatch.setattr("orbit.workflow.engine.send_mail", mail)
    path, headers, run_id = begin(client, draft)
    flush_signals()
    run = client.get(path, headers=headers).json()
    assert run["status"] == "WAITING_TIME"
    assert len(run["landing_links"]) == 4
    assert sent == []
    assert client.post(f"{path}/pause", headers=headers).json()["status"] == "PAUSED"
    expiry(run_id, "wait")
    flush_signals()
    assert sent == []
    assert client.post(f"{path}/resume", headers=headers).status_code == 200
    flush_signals()
    assert len(sent) == 4
    assert len({item.message_id for item in sent}) == 4
    run = client.get(path, headers=headers).json()
    assert run["status"] == "WAITING_EVENT"
    public = run["landing_links"][0].split(":8000")[1]
    assert client.get(public).status_code == 200
    assert client.post(f"{public}/signup").text.count("Test signup recorded.") == 1
    assert client.post(f"{public}/signup").status_code == 200
    flush_signals()
    run = client.get(path, headers=headers).json()
    assert run["status"] == "SUCCEEDED"
    kinds = [event["kind"] for event in run["events"]]
    assert kinds.count("lead.test_converted") == 1
    assert kinds.count("crm.simulated_lead") == 1
    assert kinds.count("ad.simulated_impression") == 4
    assert kinds.count("email.test_sent") == 4
    assert "event: finished" in client.get(f"{path}/stream", headers=headers).text


def test_smtp_lease_expiry_requires_reconciliation_before_any_retry(client, draft, monkeypatch):
    path, headers, run_id = begin(client, draft)
    flush_signals()
    expiry(run_id, "wait")
    with Session(engine()) as db:
        assert dispatch_one(db, lambda _: None)
        db.commit()
    with Session(engine()) as db:
        wait = db.scalars(
            select(WorkflowStep).where(
                WorkflowStep.run_id == run_id,
                WorkflowStep.node_key == "wait",
            )
        ).one()
        wait_id = wait.id
    execute_step(wait_id)

    with Session(engine()) as db:
        email = db.scalars(
            select(WorkflowStep).where(
                WorkflowStep.run_id == run_id,
                WorkflowStep.node_key == "email",
            )
        ).one()
        email_id = email.id
        pending = claim_and_advance(db, email_id, get_settings())
        assert pending is not None
        # This is the durable intent boundary. Simulate a worker loss before settlement.
        db.commit()
    with Session(engine()) as db:
        email = db.get(WorkflowStep, email_id)
        assert email is not None
        email.lease_until = now() - timedelta(seconds=1)
        db.commit()
    sweep(engine())
    count = []
    monkeypatch.setattr(
        "orbit.workflow.engine.send_mail",
        lambda _, mail: (count.append(mail), MailResult("SUCCEEDED", "Test SMTP accepted."))[1],
    )
    execute_step(email_id)
    current = client.get(path, headers=headers).json()
    assert current["status"] == "REVIEW_REQUIRED"
    assert current["uncertain_message_id"] == pending.mail.message_id
    assert count == []
    assert client.post(f"{path}/resume", headers=headers).status_code == 409
    response = client.post(
        f"{path}/reconcile/email",
        headers=headers,
        json={
            "outcome": "delivered",
            "note": "Found the stable message ID in the local inbox.",
        },
    )
    assert response.status_code == 200
    flush_signals()
    assert len(count) == 3
    assert pending.mail.message_id not in {mail.message_id for mail in count}
    with Session(engine()) as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(ActionAttempt)
                .where(
                    ActionAttempt.status == "CONFIRMED_DELIVERED",
                )
            )
            == 1
        )


def test_broker_failure_and_transient_mail_retry_are_durable(client, draft, monkeypatch):
    path, headers, run_id = begin(client, draft)

    def unavailable(_):
        raise ConnectionError("Broker temporarily down")

    with Session(engine()) as db:
        assert dispatch_one(db, unavailable)
        db.commit()
        row = db.scalars(select(WorkflowOutbox)).one()
        assert row.publish_attempts == 1
        assert row.available_at is not None
    expiry(run_id, "approval")
    flush_signals()
    ids = []

    def send(_, mail):
        ids.append(mail.message_id)
        if len(ids) == 1:
            return MailResult("TRANSIENT", "Temporary test SMTP error before send.")
        return MailResult("SUCCEEDED", "Test SMTP accepted.")

    monkeypatch.setattr("orbit.workflow.engine.send_mail", send)
    expiry(run_id, "wait")
    flush_signals()
    assert len(ids) == 1
    assert any(
        step["status"] == "RETRY_WAIT" for step in client.get(path, headers=headers).json()["steps"]
    )
    expiry(run_id, "email")
    flush_signals()
    assert ids[0] == ids[1]
    assert len(ids) == 5
    assert len(set(ids)) == 4
    with Session(engine()) as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(ChannelAction)
                .where(ChannelAction.channel == "email")
            )
            == 4
        )


def test_revoked_claim_blocks_the_next_worker_action(client, draft, monkeypatch):
    path, headers, run_id = begin(client, draft)
    flush_signals()
    waiting = client.get(path, headers=headers).json()
    assert waiting["status"] == "WAITING_TIME"
    scope = draft[0]
    claim = client.get(f"{scope}/context/claims", headers=headers).json()["items"][0]
    response = client.patch(
        f"{scope}/context/claims/{claim['id']}",
        headers=headers,
        json={
            "product_id": claim["product_id"],
            "statement": claim["statement"],
            "source": claim["source"],
            "active": False,
        },
    )
    assert response.status_code == 200
    landing = waiting["landing_links"][0].split(":8000")[1]
    assert client.get(landing).status_code == 404

    def should_not_send(*_args):
        raise AssertionError("The revoked snapshot cannot send email.")

    monkeypatch.setattr("orbit.workflow.engine.send_mail", should_not_send)
    expiry(run_id, "wait")
    flush_signals()
    failed = client.get(path, headers=headers).json()
    assert failed["status"] == "FAILED"
    assert "approved snapshot changed" in failed["error"].lower()
    assert "email.started" not in {event["kind"] for event in failed["events"]}


def test_condition_timeout_skips_crm_and_late_signup_does_not_reopen_run(
    client, draft, monkeypatch
):
    monkeypatch.setattr(
        "orbit.workflow.engine.send_mail",
        lambda *_: MailResult(
            "SUCCEEDED",
            "Test SMTP accepted.",
        ),
    )
    path, headers, run_id = begin(client, draft)
    flush_signals()
    expiry(run_id, "wait")
    flush_signals()
    waiting = client.get(path, headers=headers).json()
    assert waiting["status"] == "WAITING_EVENT"
    expiry(run_id, "converted")
    with Session(engine()) as db:
        condition = db.scalars(
            select(WorkflowStep).where(
                WorkflowStep.run_id == run_id,
                WorkflowStep.node_key == "converted",
            )
        ).one()
        condition.deadline_at = now() - timedelta(seconds=1)
        db.commit()
    flush_signals()
    public = waiting["landing_links"][0].split(":8000")[1]
    assert client.post(f"{public}/signup").status_code == 200
    flush_signals()
    completed = client.get(path, headers=headers).json()
    assert completed["status"] == "SUCCEEDED"
    assert (
        next(step for step in completed["steps"] if step["node_key"] == "crm")["status"]
        == "SKIPPED"
    )
    assert "crm.simulated_lead" not in {event["kind"] for event in completed["events"]}
