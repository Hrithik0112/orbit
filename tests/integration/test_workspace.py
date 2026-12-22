def workspace(client, name="Orbit test", *, demo=False):
    response = client.post(
        "/api/v1/workspaces", json={"name": name, "owner_name": "Owner", "demo": demo}
    )
    assert response.status_code == 201, response.text
    created = response.json()
    headers = {"Authorization": f"Bearer {created['access_key']}"}
    assert created["workspace"]["name"] == name
    assert "token_digest" not in created["workspace"]
    return f"/api/v1/workspaces/{created['workspace']['id']}", headers


def create_product(client, path, headers):
    response = client.post(
        f"{path}/context/products",
        headers=headers,
        json={"name": "Diagramming product", "description": "Creates architecture diagrams."},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_workspace_and_resource_isolation(client):
    first, first_key = workspace(client, "First")
    second, second_key = workspace(client, "Second")
    assert client.get("/api/v1/workspaces/current", headers=first_key).json()["name"] == "First"
    assert client.get(f"{first}/context/products").status_code == 401
    assert client.get(f"{first}/context/products", headers=second_key).status_code == 404
    product = create_product(client, first, first_key)
    resource = f"{second}/context/products/{product['id']}"
    assert client.delete(resource, headers=second_key).status_code == 404
    assert client.get(f"{second}/context/products", headers=second_key).json()["total"] == 0
    claim = {"product_id": product["id"], "statement": "Drafts diagrams.", "source": "Spec"}
    assert (
        client.post(f"{second}/context/claims", json=claim, headers=second_key).status_code == 404
    )
    campaign = client.post(
        f"{first}/campaigns",
        headers=first_key,
        json={"name": "First brief", "objective": "Find two testers", "budget_cents": 1234},
    ).json()
    assert client.get(f"{first}/campaigns/{campaign['id']}", headers=first_key).json() == campaign
    assert campaign["status"] == "DRAFT"
    assert client.get(f"{second}/campaigns/{campaign['id']}", headers=second_key).status_code == 404


def test_contact_import_reports_invalid_rows_and_deduplicates(client):
    path, headers = workspace(client)
    csv = (
        "name,email,segment\nAlice,ALICE@example.test,Engineering\n"
        "Repeat,alice@example.test,Sales\nInvalid,no-address,Sales\n"
        "Real,real@company.com,Engineering\n"
    )
    endpoint = f"{path}/contacts/import"
    response = client.post(endpoint, headers=headers, json={"csv": csv})
    assert response.status_code == 200
    assert response.json()["imported"] == 1
    assert response.json()["duplicates"] == 1
    assert [error["row"] for error in response.json()["errors"]] == [4, 5]
    retry = client.post(endpoint, headers=headers, json={"csv": csv}).json()
    assert (retry["imported"], retry["duplicates"]) == (0, 2)
    malformed = 'name,email,segment\nBob,bob@example.test,Sales\n"unclosed'
    assert client.post(endpoint, headers=headers, json={"csv": malformed}).status_code == 422
    contacts = client.get(f"{path}/contacts", headers=headers).json()
    assert contacts["total"] == 1
    assert contacts["items"][0]["synthetic"] is True
    assert contacts["items"][0]["email"] == "alice@example.test"


def test_claim_versions_and_audit(client):
    path, headers = workspace(client)
    product = create_product(client, path, headers)
    payload = {"product_id": product["id"], "statement": "Drafts diagrams.", "source": "Spec"}
    claims = f"{path}/context/claims"
    response = client.post(claims, headers=headers, json=payload)
    assert response.status_code == 201
    claim = response.json()
    endpoint = f"{claims}/{claim['id']}"
    assert claim["revision"] == 1
    assert client.patch(endpoint, headers=headers, json=payload).json()["revision"] == 1
    revision = client.patch(endpoint, headers=headers, json={**payload, "active": False})
    assert revision.json()["revision"] == 2
    assert (
        client.delete(f"{path}/context/products/{product['id']}", headers=headers).status_code
        == 409
    )
    assert client.delete(endpoint, headers=headers).status_code == 204
    assert (
        client.delete(f"{path}/context/products/{product['id']}", headers=headers).status_code
        == 204
    )
    events = client.get(f"{path}/audit", headers=headers).json()["items"]
    updated = [event for event in events if event["action"] == "claims.updated"]
    assert len(updated) == 1
    assert updated[0]["version"] == 2
    assert updated[0]["trace_id"] == revision.headers["X-Trace-ID"]


def test_demo_seed_is_scoped_and_paginated(client):
    path, headers = workspace(client, "Demo", demo=True)
    assert (
        client.get(f"{path}/context/products", headers=headers).json()["items"][0]["name"]
        == "Archflow"
    )
    assert client.get(f"{path}/context/personas", headers=headers).json()["total"] == 2
    assert client.get(f"{path}/context/claims", headers=headers).json()["total"] == 1
    assert client.get(f"{path}/campaigns", headers=headers).json()["total"] == 1
    contacts = client.get(f"{path}/contacts?limit=5&offset=195", headers=headers).json()
    assert contacts["total"] == 200
    assert len(contacts["items"]) == 5
    assert all(contact["synthetic"] for contact in contacts["items"])


def test_generation_review_revisions_and_job_replay(client, monkeypatch):
    from orbit.agents.jobs import execute_generation

    queued = []
    monkeypatch.setattr("apps.api.generation.publish_generation", lambda *args: queued.append(args))
    path, headers = workspace(client, "Demo", demo=True)
    other_path, other_headers = workspace(client, "Other")
    details = generation_details(client, path, headers)
    campaign, payload = details
    job = client.post(f"{campaign}/generate", headers=headers, json=payload)
    assert job.status_code == 202, job.text
    assert job.json()["status"] == "QUEUED"
    assert client.get(campaign, headers=headers).json()["status"] == "GENERATING"
    duplicate = client.post(f"{campaign}/generate", headers=headers, json=payload)
    assert duplicate.json()["id"] == job.json()["id"]
    assert len(queued) == 1
    execute_generation(*queued[0])
    execute_generation(*queued[0])
    status = client.get(f"{campaign}/generation", headers=headers).json()
    assert status["status"] == "SUCCEEDED"
    assert client.get(campaign, headers=headers).json()["status"] == "REVIEW_READY"
    stream = f"{campaign}/generation/{status['id']}/stream"
    assert "text/event-stream" in client.get(stream, headers=headers).headers["content-type"]
    assert '"status":"SUCCEEDED"' in client.get(stream, headers=headers).text
    assert client.get(stream, headers=other_headers).status_code == 404
    versions = client.get(f"{campaign}/versions", headers=headers).json()
    assert len(versions) == 1
    assert len(versions[0]["assets"]) == 12
    assert versions[0]["plan"]["target_conversions"] == 20
    assert versions[0]["plan"]["budget_cents"] == sum(
        arm["budget_cents"]
        for persona in versions[0]["plan"]["audiences"]
        for arm in persona["variants"]
    )
    assert versions[0]["plan"]["attribution_days"] == 30
    asset = versions[0]["assets"][0]
    edit = dict(asset["revision"]["content"], expected_revision=1, headline="Try a diagram")
    assert (
        client.patch(
            f"{other_path}/assets/{asset['id']}", headers=other_headers, json=edit
        ).status_code
        == 404
    )
    endpoint = f"{path}/assets/{asset['id']}"
    revision = client.patch(endpoint, headers=headers, json=edit)
    assert revision.status_code == 200, revision.text
    assert revision.json()["number"] == 2
    assert revision.json()["content_hash"] != asset["revision"]["content_hash"]
    stale = client.patch(endpoint, headers=headers, json=edit)
    assert stale.status_code == 409
    history = client.get(f"{endpoint}/versions", headers=headers).json()
    assert [row["number"] for row in history] == [2, 1]
    assert history[1] == asset["revision"]
    unsafe = client.patch(
        endpoint,
        headers=headers,
        json=dict(edit, expected_revision=2, body="Visit https://example.test"),
    )
    assert unsafe.status_code == 422
    assert len(client.get(f"{endpoint}/versions", headers=headers).json()) == 2


def generation_details(client, path, headers):
    products = client.get(f"{path}/context/products", headers=headers).json()["items"]
    personas = client.get(f"{path}/context/personas", headers=headers).json()["items"]
    campaign = client.get(f"{path}/campaigns", headers=headers).json()["items"][0]["id"]
    return f"{path}/campaigns/{campaign}", {
        "product_id": products[0]["id"],
        "persona_ids": [persona["id"] for persona in personas],
    }


def test_bad_generation_preserves_previous_review_version(client, monkeypatch):
    from uuid import uuid4

    from orbit.agents.fixtures import fixture_outputs
    from orbit.agents.jobs import execute_generation

    queued = []
    monkeypatch.setattr("apps.api.generation.publish_generation", lambda *args: queued.append(args))
    path, headers = workspace(client, "Demo", demo=True)
    campaign, payload = generation_details(client, path, headers)
    assert client.post(f"{campaign}/generate", headers=headers, json=payload).status_code == 202
    execute_generation(*queued[0])

    def invalid_claim(context):
        fixtures = fixture_outputs(context)
        fixtures["creator-v1"]["assets"][0]["claim_ids"] = [str(uuid4())]
        return fixtures

    monkeypatch.setattr("orbit.agents.jobs.fixture_outputs", invalid_claim)
    assert client.post(f"{campaign}/generate", headers=headers, json=payload).status_code == 202
    execute_generation(*queued[1])
    status = client.get(f"{campaign}/generation", headers=headers).json()
    assert status["status"] == "FAILED"
    assert status["error_code"] == "INVALID_OUTPUT"
    assert client.get(campaign, headers=headers).json()["status"] == "REVIEW_READY"
    assert [v["number"] for v in client.get(f"{campaign}/versions", headers=headers).json()] == [1]


def test_queue_failure_returns_campaign_to_draft(client, monkeypatch):
    def unavailable(*args):
        raise ConnectionError("sensitive broker connection details")

    monkeypatch.setattr("apps.api.generation.publish_generation", unavailable)
    path, headers = workspace(client, "Demo", demo=True)
    campaign, payload = generation_details(client, path, headers)
    response = client.post(f"{campaign}/generate", headers=headers, json=payload)
    assert response.status_code == 202
    assert response.json()["error_code"] == "QUEUE_UNAVAILABLE"
    assert "sensitive" not in response.text
    assert client.get(campaign, headers=headers).json()["status"] == "DRAFT"
    assert client.get(f"{campaign}/versions", headers=headers).json() == []
