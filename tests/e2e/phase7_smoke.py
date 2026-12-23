"""Live PostgreSQL hybrid retrieval, published graph and optional telemetry regression."""

import argparse
import json
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from generation_smoke import API, call
from workflow_smoke import wait_for


def queued(path, key, data):
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "Idempotency-Key": "phase-seven-smoke",
    }
    with urlopen(
        Request(API + path, data=json.dumps(data).encode(), headers=headers), timeout=10
    ) as response:
        traceparent = response.headers.get("Traceparent", "")
        return json.load(response), traceparent.split("-")[1] if traceparent else ""


def check_trace(trace_id: str, expected: set[str]) -> None:
    assert len(trace_id) == 32
    deadline = monotonic() + 35
    missing = expected
    while monotonic() < deadline:
        try:
            with urlopen(f"http://127.0.0.1:3200/api/traces/{trace_id}", timeout=5) as response:
                trace = json.load(response)
        except HTTPError as exc:
            if exc.code != 404:
                raise
        else:
            serialized = json.dumps(trace)
            assert "campaign@orbit.invalid" not in serialized
            assert "Authorization" not in serialized and "access_key" not in serialized
            missing = {name for name in expected if name not in serialized}
            if not missing:
                return
        sleep(1)
    raise AssertionError(f"Missing spans: {missing}")


def metrics() -> None:
    deadline = monotonic() + 30
    for metric in (
        "orbit_queue_publish_total",
        "orbit_model_latency_seconds_count",
        "orbit_experiment_signup_rate_count",
    ):
        while True:
            query = urlencode({"query": metric})
            with urlopen(f"http://127.0.0.1:9090/api/v1/query?{query}", timeout=5) as response:
                if json.load(response)["data"]["result"]:
                    break
            assert monotonic() < deadline, metric
            sleep(1)


def main(telemetry: bool) -> None:
    row = call(
        "/workspaces",
        body={"name": "Phase 7 smoke", "owner_name": "Smoke", "demo": True},
        status=201,
    )
    key = row["access_key"]
    scope = f"/workspaces/{row['workspace']['id']}"
    result = call(f"{scope}/retrieve", key=key, body={"query": "sketch", "method": "hybrid"})
    assert result and result[0]["kind"] == "claim" and result[0]["revision"] == 1
    assert call(f"{scope}/retrieve", key=key, body={"query": "sketch", "method": "lexical"}) == []
    other = call("/workspaces", body={"name": "Empty workspace", "owner_name": "Smoke"}, status=201)
    other_scope = f"/workspaces/{other['workspace']['id']}"
    assert (
        call(f"{other_scope}/retrieve", key=other["access_key"], body={"query": "diagramming"})
        == []
    )

    campaign_id = call(f"{scope}/campaigns", key=key)["items"][0]["id"]
    path = f"{scope}/campaigns/{campaign_id}"
    product = call(f"{scope}/context/products", key=key)["items"][0]["id"]
    personas = call(f"{scope}/context/personas", key=key)["items"]
    _, generation_trace = queued(
        f"{path}/generate",
        key,
        {
            "product_id": product,
            "persona_ids": [persona["id"] for persona in personas],
        },
    )
    deadline = monotonic() + 20
    while call(f"{path}/generation", key=key)["status"] != "SUCCEEDED":
        assert monotonic() < deadline
        sleep(0.5)
    journey = call(f"{path}/journey", key=key)
    next(node for node in journey["graph"]["nodes"] if node["key"] == "wait")["seconds"] = 1
    published = call(
        f"{path}/journey",
        key=key,
        body={
            "expected_version": 0,
            "graph": journey["graph"],
            "layout": journey["layout"],
        },
        status=201,
    )
    assert published["number"] == 1
    version = call(f"{path}/versions", key=key)[0]
    evaluation = call(
        f"{path}/evaluate", key=key, body={"campaign_version_id": version["id"]}, status=201
    )
    assert evaluation["passed"]
    decision = call(
        f"{path}/approvals",
        key=key,
        body={
            "evaluation_id": evaluation["id"],
            "verdict": "APPROVED",
        },
        status=201,
    )
    assert call(f"{path}/experiments/simulate", key=key, body={}, status=201)["closed"]
    launch, launch_trace = queued(f"{path}/launch", key, {"approval_id": decision["id"]})
    run_path = f"{scope}/runs/{launch['run_id']}"
    run = wait_for(run_path, key, "WAITING_EVENT")
    assert next(node for node in run["graph"]["nodes"] if node["key"] == "wait")["seconds"] == 1
    with urlopen(Request(run["landing_links"][0] + "/signup", method="POST"), timeout=5):
        pass
    wait_for(run_path, key, "SUCCEEDED")
    if telemetry:
        check_trace(
            generation_trace,
            {"orbit.http", "orbit.queue.publish", "orbit.worker.execute", "orbit.model.inference"},
        )
        check_trace(
            launch_trace,
            {"orbit.http", "orbit.outbox.dispatch", "orbit.queue.publish", "orbit.worker.execute"},
        )
        metrics()
    print("PostgreSQL retrieval, published graph, completed run, and requested telemetry passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--telemetry", action="store_true")
    main(parser.parse_args().telemetry)
