"""Verify local channel delivery and a persisted run with the live Compose services."""

import argparse
import json
import os
import subprocess
from time import monotonic, sleep
from typing import Any
from urllib.request import Request, urlopen
from uuid import uuid4

from generation_smoke import call, page


def wait_for(path: str, key: str, status: str, timeout: int = 30) -> Any:
    deadline = monotonic() + timeout
    while True:
        run = call(path, key=key)
        if run["status"] == status:
            return run
        assert run["status"] not in {"FAILED", "CANCELLED", "REVIEW_REQUIRED"}, run
        assert monotonic() < deadline, (status, run)
        sleep(0.5)


def inbox_matches(links: list[str]) -> list[dict[str, Any]]:
    base = os.getenv("ORBIT_TEST_MAILPIT_URL", "http://127.0.0.1:8025") + "/api/v1"
    with urlopen(f"{base}/messages?limit=50", timeout=10) as response:
        rows = json.load(response)["messages"]
    matched = []
    for row in rows:
        if not any(address["Address"].endswith("@archflow.example") for address in row["To"]):
            continue
        with urlopen(f"{base}/message/{row['ID']}", timeout=10) as response:
            mail = json.load(response)
        if any(link in mail["Text"] for link in links):
            matched.append(mail)
    return matched


def compose_command() -> list[str]:
    return (
        ["sh", "scripts/demo.sh", "compose"]
        if os.getenv("ORBIT_TEST_STACK") == "demo"
        else [
            "docker",
            "compose",
        ]
    )


def main(restart_worker: bool) -> None:
    created = call(
        "/workspaces",
        body={
            "name": f"Workflow smoke {uuid4().hex[:8]}",
            "owner_name": "Workflow smoke",
            "demo": True,
        },
        status=201,
    )
    key = created["access_key"]
    scope = f"/workspaces/{created['workspace']['id']}"
    campaign_id = call(f"{scope}/campaigns", key=key)["items"][0]["id"]
    campaign = f"{scope}/campaigns/{campaign_id}"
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
    generation = page(f"/api/campaigns/{campaign_id}/generation/{job['id']}/stream", key)
    assert '"status":"SUCCEEDED"' in generation
    version = call(f"{campaign}/versions", key=key)[0]
    evaluation = call(
        f"{campaign}/evaluate", key=key, body={"campaign_version_id": version["id"]}, status=201
    )
    assert evaluation["passed"]
    approval = call(
        f"{campaign}/approvals",
        key=key,
        body={"evaluation_id": evaluation["id"], "verdict": "APPROVED"},
        status=201,
    )

    def launch() -> Any:
        return call(
            f"{campaign}/launch",
            key=key,
            body={"approval_id": approval["id"]},
            idempotency_key="workflow-smoke-launch",
            status=202,
        )

    created_run = launch()
    assert launch()["run_id"] == created_run["run_id"]
    run_id = created_run["run_id"]
    path = f"{scope}/runs/{run_id}"
    waiting = wait_for(path, key, "WAITING_EVENT")
    links = waiting["landing_links"]
    assert len(links) == 4
    assert len(inbox_matches(links)) == len(links)
    assert "Run timeline" in page(f"/runs/{run_id}", key)

    try:
        if restart_worker:
            subprocess.run([*compose_command(), "stop", "worker"], check=True, timeout=20)
        for _ in range(2):
            address = Request(links[0] + "/signup", method="POST")
            with urlopen(address, timeout=10) as response:
                assert b"Test signup recorded" in response.read()
        if restart_worker:
            assert call(path, key=key)["status"] == "WAITING_EVENT"
    finally:
        if restart_worker:
            subprocess.run([*compose_command(), "start", "worker"], check=True, timeout=20)

    completed = wait_for(path, key, "SUCCEEDED")
    kinds = [event["kind"] for event in completed["events"]]
    assert kinds.count("lead.test_converted") == 1
    assert kinds.count("crm.simulated_lead") == 1
    assert kinds.count("ad.simulated_impression") == 4
    assert kinds.count("email.test_sent") == 4
    assert len(inbox_matches(links)) == 4
    timeline = page(f"/api/runs/{run_id}/stream", key)
    assert "crm.simulated_lead" in timeline and "event: finished" in timeline
    print(
        "Verified four Mailpit messages, one conversion, one CRM lead and the final SSE timeline."
    )
    if restart_worker:
        print("Verified the run resumed from PostgreSQL after a worker stop and start.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--restart-worker", action="store_true")
    main(parser.parse_args().restart_worker)
