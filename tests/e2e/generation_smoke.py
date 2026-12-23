"""Smoke test the fixture provider through the running API, worker and web app."""

import json
import os
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

API = os.getenv("ORBIT_TEST_API_URL", "http://127.0.0.1:8000") + "/api/v1"
WEB = os.getenv("ORBIT_TEST_WEB_URL", "http://127.0.0.1:3000")


def call(
    path: str,
    *,
    key: str = "",
    body: dict[str, Any] | None = None,
    method: str | None = None,
    status: int = 200,
    idempotency_key: str | None = None,
) -> Any:
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    request = Request(
        API + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers=headers,
        method=method,
    )
    try:
        with urlopen(request, timeout=10) as response:
            assert response.status == status
            return json.load(response)
    except HTTPError as error:
        assert error.code == status, (error.code, error.read().decode())
        return json.load(error)


def page(path: str, key: str) -> str:
    with urlopen(
        Request(WEB + path, headers={"Cookie": f"orbit_workspace={key}"}), timeout=12
    ) as response:
        assert response.status == 200
        return response.read().decode()


def main() -> None:
    workspace = call(
        "/workspaces",
        body={
            "name": f"Generation smoke {uuid4().hex[:8]}",
            "owner_name": "Smoke check",
            "demo": True,
        },
        status=201,
    )
    key = workspace["access_key"]
    scope = f"/workspaces/{workspace['workspace']['id']}"
    product = call(f"{scope}/context/products", key=key)["items"][0]
    personas = call(f"{scope}/context/personas", key=key)["items"]
    campaign_id = call(f"{scope}/campaigns", key=key)["items"][0]["id"]
    campaign = f"{scope}/campaigns/{campaign_id}"
    payload = {"product_id": product["id"], "persona_ids": [persona["id"] for persona in personas]}

    def generate() -> None:
        job = call(f"{campaign}/generate", key=key, body=payload, status=202)
        assert job["status"] == "QUEUED", job
        stream = page(f"/api/campaigns/{campaign_id}/generation/{job['id']}/stream", key)
        snapshots = [
            json.loads(line[6:]) for line in stream.splitlines() if line.startswith("data: ")
        ]
        assert snapshots and snapshots[-1]["status"] == "SUCCEEDED", snapshots

    generate()
    version = call(f"{campaign}/versions", key=key)[0]
    assert version["number"] == 1
    assert len(version["assets"]) == 12
    assert any(asset["revision"]["content"]["claim_ids"] for asset in version["assets"])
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
    launch = call(
        f"{campaign}/launch",
        key=key,
        body={"approval_id": approval["id"]},
        idempotency_key="smoke-confirm-launch",
        status=202,
    )
    assert launch["status"] == "AUTHORIZED"
    assert "Approved snapshot." in page(f"/campaigns/{campaign_id}", key)
    assert (
        call(f"{scope}/runs/{launch['run_id']}/cancel", key=key, method="POST")["status"]
        == "CANCELLED"
    )
    asset = version["assets"][0]
    endpoint = f"{scope}/assets/{asset['id']}"
    revised = call(
        endpoint,
        key=key,
        method="PATCH",
        body={
            **asset["revision"]["content"],
            "headline": "Updated smoke headline",
            "expected_revision": 1,
        },
    )
    assert revised["number"] == 2
    assert revised["content_hash"] != asset["revision"]["content_hash"]
    assert "Updated smoke headline" in page(f"/campaigns/{campaign_id}", key)
    call(
        f"{campaign}/launch",
        key=key,
        body={"approval_id": approval["id"]},
        idempotency_key="smoke-confirm-launch",
        status=409,
    )
    assert call(f"{campaign}/review", key=key)["decision"]["status"] == "SUPERSEDED"

    generate()
    versions = call(f"{campaign}/versions", key=key)
    assert [version["number"] for version in versions] == [2, 1]
    assert [revision["number"] for revision in call(f"{endpoint}/versions", key=key)] == [2, 1]
    assert "Campaign plan" in page(f"/campaigns/{campaign_id}?version=1", key)
    print("Fixture generation, evaluation, gated authorization, and stale approval checks passed.")


if __name__ == "__main__":
    main()
