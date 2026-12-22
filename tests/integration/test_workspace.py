from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from orbit.config import get_settings
from orbit.db.session import engine_for
from sqlalchemy import event

from apps.api.main import app


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'orbit.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    get_settings.cache_clear()
    engine = engine_for(url)

    @event.listens_for(engine, "connect")
    def enforce_foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")

    config = Config("alembic.ini")
    command.upgrade(config, "head")
    with TestClient(app) as http:
        yield http
    command.downgrade(config, "base")
    engine.dispose()
    engine_for.cache_clear()
    get_settings.cache_clear()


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
