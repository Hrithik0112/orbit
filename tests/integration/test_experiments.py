from datetime import UTC, datetime, timedelta
from uuid import UUID

from orbit.config import get_settings
from orbit.db.models import AllocationProposal, Experiment, ExperimentAssignment
from orbit.db.session import engine_for
from orbit.experiments.ingestion import record_engagement
from orbit.workflow.channels import MailResult
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_review import decide, evaluate, launch, workspace
from test_review import draft as draft
from test_workflow import begin, expiry, flush_signals

CLEAR_WINNER = {
    "probability_a": 0.05,
    "probability_b": 0.8,
    "seed": 42,
    "max_contacts_per_persona": 100,
}


def simulation(client, campaign, headers, configuration=CLEAR_WINNER):
    response = client.post(f"{campaign}/experiments/simulate", headers=headers, json=configuration)
    assert response.status_code == 201, response.text
    return response.json()


def proposal_for(client, campaign, headers, experiment):
    response = client.post(
        f"{campaign}/optimize",
        headers=headers,
        json={"experiment_id": experiment["experiment_id"]},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_simulated_experiment_proposal_approval_new_version_and_outcome(client, draft):
    scope, campaign, headers, version = draft
    baseline = simulation(client, campaign, headers)
    assert baseline["closed"] and baseline["provenance"] == "simulated"
    assert [arm["assigned"] for arm in baseline["arms"]] == [100, 100]
    assert baseline["comparison"]["winner"] == "B"
    assert baseline["comparison"]["confidence_interval"][0] > 0
    assert sum(arm["simulated_spend_cents"] for arm in baseline["arms"]) == 10_000
    assert simulation(client, campaign, headers) == baseline
    assert client.get(f"{campaign}/analytics", headers=headers).json() is None
    filtered = client.get(
        f"{campaign}/analytics",
        headers=headers,
        params={
            "provenance": "simulated",
            "segment": "Engineering managers",
            "variant": "B",
        },
    ).json()
    assert filtered["comparison"]["status"] == "EXPLORATORY"
    assert [arm["assigned"] for arm in filtered["arms"]] == [0, 50]
    experiment_id = baseline["experiment_id"]
    mismatch = client.get(
        f"{campaign}/analytics", headers=headers, params={"experiment_id": experiment_id}
    )
    assert mismatch.status_code == 404

    proposed = proposal_for(client, campaign, headers, baseline)
    assert proposed["status"] == "PROPOSED"
    assert proposed["evidence"] == baseline
    assert proposal_for(client, campaign, headers, baseline)["id"] == proposed["id"]
    endpoint = f"{scope}/proposals/{proposed['id']}"
    assert client.post(f"{endpoint}/apply", headers=headers).status_code == 409
    other, other_headers = workspace(client, "Unrelated")
    assert (
        client.post(f"{other}/proposals/{proposed['id']}/apply", headers=other_headers).status_code
        == 404
    )
    approved = client.post(f"{endpoint}/decision", headers=headers, json={"verdict": "APPROVE"})
    assert approved.json()["status"] == "APPROVED"
    applied = client.post(f"{endpoint}/apply", headers=headers).json()
    assert applied["status"] == "APPLIED"
    assert client.post(f"{endpoint}/apply", headers=headers).json() == applied
    versions = client.get(f"{campaign}/versions", headers=headers).json()
    assert len(versions) == 2
    assert versions[1] == version
    updated = versions[0]
    assert updated["number"] == 2 and updated["id"] == applied["applied_version_id"]
    assert sorted(a["revision"]["content_hash"] for a in updated["assets"]) == sorted(
        a["revision"]["content_hash"] for a in version["assets"]
    )
    totals = {
        v: sum(
            arm["budget_cents"]
            for audience in updated["plan"]["audiences"]
            for arm in audience["variants"]
            if arm["key"] == v
        )
        for v in ("A", "B")
    }
    assert totals == {"A": 4000, "B": 6000}
    assert client.get(campaign, headers=headers).json()["status"] == "REVIEW_READY"

    unexpected_config = client.post(
        f"{campaign}/experiments/simulate",
        headers=headers,
        json={
            **CLEAR_WINNER,
            "seed": 7,
        },
    )
    assert unexpected_config.status_code == 409
    followup = simulation(client, campaign, headers)
    assert followup["experiment_id"] != baseline["experiment_id"]
    assert [arm["allocation_cents"] for arm in followup["arms"]] == [4000, 6000]
    insight = client.get(f"{scope}/insights", headers=headers).json()
    assert len(insight) == 1
    assert insight[0]["evidence"] == {"before": baseline, "after": followup}
    assert client.get(f"{campaign}/proposals", headers=headers).json()[0]["status"] == "MEASURED"

    reevaluated = evaluate(client, campaign, headers, updated)
    fresh = decide(client, campaign, headers, reevaluated).json()
    launched = launch(client, campaign, headers, fresh["id"], "optimization-followup")
    assert launched.status_code == 202, launched.text
    observed = client.get(f"{campaign}/analytics", headers=headers).json()
    assert observed["provenance"] == "observed_local"
    assert observed["experiment_id"] != followup["experiment_id"]


def test_small_cohort_and_predeclared_horizon_block_inference(client, draft):
    scope, campaign, headers, _ = draft
    tiny = simulation(client, campaign, headers, {**CLEAR_WINNER, "max_contacts_per_persona": 2})
    assert tiny["comparison"]["status"] == "INSUFFICIENT_SAMPLE"
    assert tiny["comparison"]["p_value"] is None
    result = proposal_for(client, campaign, headers, tiny)
    assert result["status"] == "INSUFFICIENT_EVIDENCE"
    assert (
        client.post(
            f"{scope}/proposals/{result['id']}/decision",
            headers=headers,
            json={"verdict": "APPROVE"},
        ).status_code
        == 409
    )

    begin(client, draft)
    observed = client.get(f"{campaign}/analytics", headers=headers).json()
    assert observed["comparison"]["status"] == "COLLECTING"
    experiment_id = observed["experiment_id"]
    assert (
        client.post(f"{campaign}/experiments/{experiment_id}/finalize", headers=headers).status_code
        == 409
    )
    with Session(engine_for(get_settings().database_url)) as db:
        experiment = db.get(Experiment, UUID(experiment_id))
        assert experiment is not None
        experiment.ends_at = datetime.now(UTC) - timedelta(microseconds=1)
        db.commit()
    final = client.post(f"{campaign}/experiments/{experiment_id}/finalize", headers=headers).json()
    assert final["comparison"]["status"] == "INSUFFICIENT_SAMPLE"


def test_observed_workflow_events_deduplicate_and_stay_separate(client, draft, monkeypatch):
    path, campaign, headers, _ = draft
    run_path, _, run_id = begin(client, draft)
    monkeypatch.setattr(
        "orbit.workflow.engine.send_mail", lambda *_: MailResult("SUCCEEDED", "Test sent.")
    )
    flush_signals()
    expiry(run_id, "wait")
    flush_signals()
    details = client.get(run_path, headers=headers).json()
    address = details["landing_links"][0].split(":8000")[1]
    assert client.post(f"{address}/signup").status_code == 200
    assert client.post(f"{address}/signup").status_code == 200
    flush_signals()
    observed = client.get(f"{campaign}/analytics", headers=headers).json()
    assert sum(arm["assigned"] for arm in observed["arms"]) == 4
    assert sum(arm["emails"] for arm in observed["arms"]) == 4
    assert sum(arm["converted"] for arm in observed["arms"]) == 1
    assert observed["comparison"]["p_value"] is None
    experiment = simulation(client, campaign, headers)
    assert sum(arm["converted"] for arm in experiment["arms"]) > 1
    assert client.get(f"{campaign}/analytics", headers=headers).json() == observed
    rows = client.get(f"{campaign}/experiments", headers=headers).json()
    assert {row["provenance"] for row in rows} == {"observed_local", "simulated"}

    with Session(engine_for(get_settings().database_url)) as db:
        cohort = db.get(Experiment, UUID(observed["experiment_id"]))
        assert cohort is not None
        assignment = db.scalars(
            select(ExperimentAssignment)
            .where(
                ExperimentAssignment.experiment_id == UUID(experiment["experiment_id"]),
            )
            .limit(1)
        ).one()
        assert not record_engagement(
            db,
            cohort,
            assignment,
            kind="converted",
            source_key="wrong-scope-test",
            occurred_at=datetime.now(UTC),
        )
        original = list(
            db.scalars(
                select(ExperimentAssignment).where(
                    ExperimentAssignment.experiment_id == cohort.id,
                )
            )
        )
        pairs = {(item.contact_id, item.variant) for item in original}
    approval_id = client.get(f"{campaign}/review", headers=headers).json()["decision"]["id"]
    assert (
        launch(client, campaign, headers, approval_id, "repeat-observed-cohort").status_code == 202
    )
    with Session(engine_for(get_settings().database_url)) as db:
        current = list(
            db.scalars(
                select(ExperimentAssignment).where(
                    ExperimentAssignment.experiment_id == UUID(observed["experiment_id"]),
                )
            )
        )
        assert {(item.contact_id, item.variant) for item in current} == pairs
    assert client.get(f"{path}/campaigns", headers=headers).status_code == 200


def test_proposal_cannot_apply_mutated_or_stale_budget(client, draft):
    scope, campaign, headers, version = draft
    result = simulation(client, campaign, headers)
    proposed = proposal_for(client, campaign, headers, result)
    endpoint = f"{scope}/proposals/{proposed['id']}"
    assert (
        client.post(
            f"{endpoint}/decision", headers=headers, json={"verdict": "APPROVE"}
        ).status_code
        == 200
    )
    with Session(engine_for(get_settings().database_url)) as db:
        row = db.get(AllocationProposal, UUID(proposed["id"]))
        assert row is not None
        original = row.change
        amounts = [{**entry, "budget_cents": 1} for entry in row.change["after"]]
        row.change = {**row.change, "after": amounts}
        db.commit()
        assert client.post(f"{endpoint}/apply", headers=headers).status_code == 409
        row.change = original
        db.commit()

    asset = version["assets"][0]
    revised = client.patch(
        f"{scope}/assets/{asset['id']}",
        headers=headers,
        json={
            **asset["revision"]["content"],
            "headline": "Start a trial",
            "expected_revision": 1,
        },
    )
    assert revised.status_code == 200
    assert client.post(f"{endpoint}/apply", headers=headers).status_code == 409
