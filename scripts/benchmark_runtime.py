"""Measure local CRUD and worker recovery on the isolated orbit-demo Compose project."""

import argparse
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from math import ceil
from pathlib import Path
from statistics import median
from time import monotonic, sleep
from typing import Any
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

BASE = "http://127.0.0.1:8100"
COMPOSE = ["sh", "scripts/demo.sh", "compose"]

# Runs in the isolated dispatcher. Only send notifications for these test run IDs.
REPLAY = """
import json
import sys
from uuid import UUID
from sqlalchemy import select
from sqlalchemy.orm import Session
from orbit.config import get_settings
from orbit.db.models import WorkflowStep
from orbit.db.session import engine_for
from orbit.workers.app import publish_workflow_step

ids = [UUID(key) for key in json.load(sys.stdin)]
with Session(engine_for(get_settings().database_url)) as session:
    steps = list(session.scalars(select(WorkflowStep.id).where(
        WorkflowStep.run_id.in_(ids), WorkflowStep.node_key.in_(["ads", "converted"]),
    )))
assert len(steps) == 2 * len(ids)
for step in steps:
    publish_workflow_step(step)
    publish_workflow_step(step)
"""


def call(
    path: str,
    *,
    key: str = "",
    payload: dict | None = None,
    method: str | None = None,
    idempotency: str | None = None,
) -> Any:
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    if idempotency:
        headers["Idempotency-Key"] = idempotency
    data = json.dumps(payload).encode() if payload is not None else None
    with urlopen(
        Request(BASE + "/api/v1" + path, data=data, headers=headers, method=method), timeout=15
    ) as response:
        return json.load(response) if response.status != 204 else None


def sample(values: list[float]) -> dict:
    return {
        "count": len(values),
        "p50_ms": round(median(values), 2),
        "p95_ms": round(sorted(values)[ceil(len(values) * 0.95) - 1], 2),
    }


def workspace(name: str) -> tuple[str, str]:
    created = call("/workspaces", payload={"name": name, "owner_name": "Benchmark", "demo": True})
    return f"/workspaces/{created['workspace']['id']}", created["access_key"]


def crud_benchmark() -> dict:
    root, key = workspace("CRUD benchmark")
    data = "name,email,segment\n" + "".join(
        f"Benchmark {number},bench-{number}@orbit.example,Engineering managers\n"
        for number in range(800)
    )
    assert call(root + "/contacts/import", key=key, payload={"csv": data})["imported"] == 800
    assert call(root + "/contacts?limit=1", key=key)["total"] == 1000
    durations: dict[str, list[float]] = {
        key: [] for key in ("create", "list", "update", "delete", "contacts")
    }

    def time_call(label: str, endpoint: str, **options: Any) -> Any:
        start = monotonic()
        value = call(endpoint, key=key, **options)
        durations[label].append((monotonic() - start) * 1000)
        return value

    for number in range(25):
        collection = root + "/context/personas"
        payload = {"name": f"Benchmark persona {number}", "description": "Synthetic CRUD sample."}
        persona = time_call("create", collection, payload=payload)
        resource = collection + "/" + persona["id"]
        time_call("list", collection)
        time_call("update", resource, method="PATCH", payload={**payload, "description": "Edited."})
        time_call("delete", resource, method="DELETE")
        time_call("contacts", root + "/contacts?offset=475")
    return {
        "contacts": 1000,
        "overall": sample([n for values in durations.values() for n in values]),
        "by_operation": {key: sample(values) for key, values in durations.items()},
    }


def prep(index: int) -> tuple[str, str, str, float, str]:
    root, key = workspace(f"Recovery benchmark {index + 1}")
    campaign_id = call(root + "/campaigns", key=key)["items"][0]["id"]
    campaign = f"{root}/campaigns/{campaign_id}"
    product = call(root + "/context/products", key=key)["items"][0]["id"]
    personas = call(root + "/context/personas", key=key)["items"]
    start = monotonic()
    call(
        campaign + "/generate",
        key=key,
        payload={
            "product_id": product,
            "persona_ids": [row["id"] for row in personas],
        },
    )
    while True:
        status = call(campaign + "/generation", key=key)["status"]
        if status == "SUCCEEDED":
            break
        assert status != "FAILED" and monotonic() - start < 120, status
        sleep(0.2)
    generation_ms = (monotonic() - start) * 1000
    version = call(campaign + "/versions", key=key)[0]
    evaluation = call(
        campaign + "/evaluate", key=key, payload={"campaign_version_id": version["id"]}
    )
    assert evaluation["passed"]
    approval = call(
        campaign + "/approvals",
        key=key,
        payload={
            "evaluation_id": evaluation["id"],
            "verdict": "APPROVED",
        },
    )
    return root, key, campaign + "/launch", generation_ms, approval["id"]


def wait_all(runs: list[tuple[str, str]], desired: str, *, seconds: int = 120) -> list[dict]:
    deadline = monotonic() + seconds
    with ThreadPoolExecutor(max_workers=8) as pool:
        while monotonic() < deadline:
            results = list(pool.map(lambda item: call(item[0], key=item[1]), runs))
            for result in results:
                assert result["status"] not in {"FAILED", "CANCELLED", "REVIEW_REQUIRED"}, (
                    result["id"],
                    result["status"],
                    result["error"],
                )
            if all(result["status"] == desired for result in results):
                return results
            sleep(0.5)
    raise RuntimeError(f"Runs did not all reach {desired}.")


def submit_twice(link: str) -> None:
    parts = urlsplit(link)
    assert parts.scheme == "http" and parts.netloc == "127.0.0.1:8100"
    for _ in range(2):
        with urlopen(Request(link + "/signup", method="POST"), timeout=10) as response:
            assert b"Test signup recorded" in response.read()


def recovery(count: int) -> dict:
    with ThreadPoolExecutor(max_workers=4) as pool:
        prepared = list(pool.map(prep, range(count)))
    start = monotonic()
    runs = []
    for root, key, endpoint, _, approval_id in prepared:
        result = call(
            endpoint,
            key=key,
            payload={"approval_id": approval_id},
            idempotency="benchmark-recovery-" + uuid4().hex,
        )
        runs.append((f"{root}/runs/{result['run_id']}", key))
    waiting = wait_all(runs, "WAITING_EVENT")
    stopped_at = monotonic()
    try:
        subprocess.run([*COMPOSE, "stop", "worker"], check=True, timeout=25)
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(submit_twice, [row["landing_links"][0] for row in waiting]))
        subprocess.run(
            [*COMPOSE, "exec", "-T", "dispatcher", "python", "-c", REPLAY],
            input=json.dumps([row["id"] for row in waiting]),
            text=True,
            check=True,
            timeout=30,
        )
    finally:
        subprocess.run([*COMPOSE, "start", "worker"], check=True, timeout=25)
    completed = wait_all(runs, "SUCCEEDED")
    elapsed = monotonic() - start
    duration = []
    smtp_durations = []
    duplicates = 0
    for row in completed:
        kinds = [event["kind"] for event in row["events"]]
        for kind, expected in {
            "email.test_sent": 4,
            "ad.simulated_impression": 4,
            "lead.test_converted": 1,
            "crm.simulated_lead": 1,
        }.items():
            duplicates += max(kinds.count(kind) - expected, 0)
            assert kinds.count(kind) == expected, (row["id"], kind, kinds.count(kind))
        began_email = None
        for event in row["events"]:
            if event["kind"] == "email.started":
                began_email = datetime.fromisoformat(event["created_at"])
            elif event["kind"] == "email.test_sent" and began_email is not None:
                smtp_durations.append(
                    (datetime.fromisoformat(event["created_at"]) - began_email).total_seconds()
                    * 1000
                )
                began_email = None
        terminal = next(event for event in row["events"] if event["kind"] == "run.succeeded")
        duration.append(
            (
                datetime.fromisoformat(terminal["created_at"])
                - datetime.fromisoformat(row["created_at"])
            ).total_seconds()
            * 1000
        )
    return {
        "runs": count,
        "restored_runs": len(completed),
        "replayed_notifications": 4 * count,
        "duplicate_channel_effects": duplicates,
        "batch_seconds": round(elapsed, 2),
        "runs_per_minute": round(60 * count / elapsed, 2),
        "stop_to_all_complete_seconds": round(monotonic() - stopped_at, 2),
        "run_duration": sample(duration),
        "email_action_wall_time": sample(smtp_durations),
        "fixture_generation_wall_time": sample(
            [entry[3] for entry in prepared],
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=20, choices=range(1, 21))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    health = call("/health")
    assert health["simulation_mode"] and health["model_provider"] == "fixture"
    report = json.dumps({"crud": crud_benchmark(), "recovery": recovery(args.runs)}, indent=2)
    if args.output:
        args.output.write_text(report + "\n")
    print(report)


if __name__ == "__main__":
    main()
