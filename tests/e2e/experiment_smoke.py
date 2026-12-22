"""Verify Phase 5 through the live API, Celery, PostgreSQL, and the analytics page."""

from urllib.request import Request, urlopen
from uuid import uuid4

from generation_smoke import call, page
from workflow_smoke import wait_for

CONFIG = {"probability_a": 0.05, "probability_b": 0.8, "seed": 42, "max_contacts_per_persona": 100}


def main() -> None:
    created = call(
        "/workspaces",
        body={
            "name": f"Experiment smoke {uuid4().hex[:8]}",
            "owner_name": "Experiment smoke",
            "demo": True,
        },
        status=201,
    )
    key = created["access_key"]
    scope = f"/workspaces/{created['workspace']['id']}"
    campaign_id = call(f"{scope}/campaigns", key=key)["items"][0]["id"]
    campaign = f"{scope}/campaigns/{campaign_id}"
    analytics = f"/campaigns/{campaign_id}/analytics"
    product = call(f"{scope}/context/products", key=key)["items"][0]
    personas = call(f"{scope}/context/personas", key=key)["items"]
    job = call(
        f"{campaign}/generate",
        key=key,
        body={
            "product_id": product["id"],
            "persona_ids": [row["id"] for row in personas],
        },
        status=202,
    )
    assert '"status":"SUCCEEDED"' in page(
        f"/api/campaigns/{campaign_id}/generation/{job['id']}/stream", key
    )
    version = call(f"{campaign}/versions", key=key)[0]

    def launch(current: dict, token: str) -> str:
        evaluation = call(
            f"{campaign}/evaluate", key=key, body={"campaign_version_id": current["id"]}, status=201
        )
        assert evaluation["passed"]
        approval = call(
            f"{campaign}/approvals",
            key=key,
            body={"evaluation_id": evaluation["id"], "verdict": "APPROVED"},
            status=201,
        )
        run = call(
            f"{campaign}/launch",
            key=key,
            body={"approval_id": approval["id"]},
            idempotency_key=token,
            status=202,
        )
        return f"{scope}/runs/{run['run_id']}"

    def convert(run_path: str) -> None:
        waiting = wait_for(run_path, key, "WAITING_EVENT")
        signup = waiting["landing_links"][0] + "/signup"
        for _ in range(2):
            with urlopen(Request(signup, method="POST"), timeout=10) as response:
                assert b"Test signup recorded" in response.read()
        wait_for(run_path, key, "SUCCEEDED")

    convert(launch(version, "experiment-baseline-run"))
    observed = call(f"{campaign}/analytics", key=key)
    assert observed["provenance"] == "observed_local" and observed["comparison"]["winner"] is None
    assert sum(arm["converted"] for arm in observed["arms"]) == 1
    assert sum(arm["emails"] for arm in observed["arms"]) == 4
    assert "Observed locally" in page(analytics, key)

    simulated = call(f"{campaign}/experiments/simulate", key=key, body=CONFIG, status=201)
    assert simulated["comparison"]["winner"] == "B"
    assert sum(arm["assigned"] for arm in simulated["arms"]) == 200
    assert call(f"{campaign}/analytics", key=key) == observed
    proposal = call(
        f"{campaign}/optimize",
        key=key,
        body={
            "experiment_id": simulated["experiment_id"],
        },
        status=201,
    )
    assert proposal["status"] == "PROPOSED"
    endpoint = f"{scope}/proposals/{proposal['id']}"
    call(f"{endpoint}/apply", key=key, method="POST", status=409)
    assert (
        call(f"{endpoint}/decision", key=key, body={"verdict": "APPROVE"})["status"] == "APPROVED"
    )
    applied = call(f"{endpoint}/apply", key=key, method="POST")
    assert applied["status"] == "APPLIED"
    newer = call(f"{campaign}/versions", key=key)[0]
    assert newer["id"] == applied["applied_version_id"] and newer["number"] == 2

    after = call(f"{campaign}/experiments/simulate", key=key, body=CONFIG, status=201)
    assert [arm["allocation_cents"] for arm in after["arms"]] == [4000, 6000]
    insights = call(f"{scope}/insights?campaign_id={campaign_id}", key=key)
    assert insights[0]["evidence"] == {"before": simulated, "after": after}
    assert "Recorded follow-up" in page(f"{analytics}?provenance=simulated", key)
    convert(launch(newer, "experiment-followup-run"))
    observed_after = call(f"{campaign}/analytics", key=key)
    assert observed_after["experiment_id"] != observed["experiment_id"]
    assert sum(arm["converted"] for arm in observed_after["arms"]) == 1
    print(
        "Verified separate event provenance, fixed-horizon evidence, "
        "approved allocation, and a completed v2 run."
    )


if __name__ == "__main__":
    main()
