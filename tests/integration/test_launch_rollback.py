from orbit.config import get_settings
from orbit.db.models import Experiment, LaunchRequest, WorkflowOutbox, WorkflowRun
from orbit.db.session import engine_for
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from test_review import decide, evaluate, launch
from test_review import draft as draft

from apps.api import review


def test_launch_and_outbox_roll_back_together(client, draft, monkeypatch):
    _, campaign, headers, version = draft
    approval = decide(
        client, campaign, headers, evaluate(client, campaign, headers, version)
    ).json()
    create = review.make_run

    def stop_before_commit(*args, **kwargs):
        db = args[0]
        create(*args, **kwargs)
        db.flush()
        assert db.scalar(select(func.count()).select_from(WorkflowOutbox)) == 1
        raise review.ReviewBlocked("Injected failure after writing the launch and outbox.")

    monkeypatch.setattr(review, "make_run", stop_before_commit)
    attempt = launch(client, campaign, headers, approval["id"], key="phase-six-rollback")
    assert attempt.status_code == 409
    with Session(engine_for(get_settings().database_url)) as db:
        for table in (Experiment, LaunchRequest, WorkflowRun, WorkflowOutbox):
            assert db.scalar(select(func.count()).select_from(table)) == 0
    assert client.get(campaign, headers=headers).json()["status"] == "APPROVED"

    monkeypatch.setattr(review, "make_run", create)
    retry = launch(client, campaign, headers, approval["id"], key="phase-six-rollback")
    assert retry.status_code == 202
