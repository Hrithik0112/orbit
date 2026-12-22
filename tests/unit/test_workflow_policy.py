from uuid import uuid4

import pytest
from orbit.config import Settings
from orbit.workflow.channels import Mail, send_mail
from orbit.workflow.graph import Graph, Node, local_trial


def test_graph_rejects_cycle_and_invalid_wait():
    assert len(local_trial(2, 45).nodes) == 8
    with pytest.raises(ValueError):
        Node(key="wait", next="email", seconds=0)
    with pytest.raises(ValueError):
        Graph(
            version="local-trial-v1",
            entry="approval",
            nodes=(
                Node(key="approval", next="email"),
                Node(key="email", next="approval"),
                Node(key="end"),
            ),
        )


def test_smtp_rejects_non_synthetic_destination_before_connecting(monkeypatch):
    def no_network(*_args, **_kwargs):
        pytest.fail("SMTP connection must not open for an external address")

    monkeypatch.setattr("orbit.workflow.channels.smtplib.SMTP", no_network)
    outcome = send_mail(
        Settings(_env_file=None),
        Mail(
            "someone@real-company.com",
            "Start a trial",
            "Learn more.",
            "Try it",
            uuid4(),
            "<id@orbit.invalid>",
        ),
    )
    assert outcome.status == "FAILED"
