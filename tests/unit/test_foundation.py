import asyncio

import pytest
from fastapi.testclient import TestClient
from orbit.config import Settings, get_settings
from orbit.llm.provider import FixtureProvider
from pydantic import BaseModel, ConfigDict, ValidationError

from apps.api.main import app


@pytest.fixture(autouse=True)
def isolated_settings():
    app.dependency_overrides.clear()
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_simulation_cannot_be_disabled():
    with pytest.raises(ValidationError, match="simulation mode only"):
        Settings(_env_file=None, simulation_mode=False)


def test_external_smtp_rejected():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, smtp_host="smtp.example.com")


def test_ollama_requires_explicit_model():
    with pytest.raises(ValidationError, match="OLLAMA_MODEL"):
        Settings(_env_file=None, model_provider="ollama", ollama_model="")


def test_health_is_not_readiness(monkeypatch):
    monkeypatch.setattr("apps.api.main.get_settings", lambda: Settings(_env_file=None))
    response = TestClient(app).get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["simulation_mode"] is True
    assert response.headers["x-trace-id"]


@pytest.mark.parametrize("available", [True, False])
def test_readiness_aggregates_dependencies(monkeypatch, available):
    async def checks(settings):
        return {"database": {"status": "ok" if available else "unavailable"}}

    monkeypatch.setattr("apps.api.main.check_dependencies", checks)
    response = TestClient(app).get("/api/v1/ready")
    assert response.status_code == (200 if available else 503)
    if not available:
        assert response.json()["code"] == "DEPENDENCY_UNAVAILABLE"
        assert response.json()["trace_id"] == response.headers["x-trace-id"]


def test_fixture_provider_validates_unknown_fields():
    class Output(BaseModel):
        model_config = ConfigDict(extra="forbid")
        title: str

    provider = FixtureProvider(
        {"valid-v1": {"title": "Trial campaign"}, "invalid-v1": {"title": "Bad", "unknown": True}}
    )
    output = asyncio.run(provider.generate(Output, prompt_version="valid-v1", context={}))
    assert output.title == "Trial campaign"
    with pytest.raises(ValidationError):
        asyncio.run(provider.generate(Output, prompt_version="invalid-v1", context={}))
    with pytest.raises(ValueError, match="Unknown fixture"):
        asyncio.run(provider.generate(Output, prompt_version="missing", context={}))


def test_dependency_failures_are_sanitized(monkeypatch):
    from orbit.readiness import check_dependencies

    def unavailable(settings):
        raise RuntimeError("secret connection string")

    for name in ("_database", "_redis", "_smtp"):
        monkeypatch.setattr(f"orbit.readiness.{name}", unavailable)
    checks = asyncio.run(check_dependencies(Settings(_env_file=None)))
    assert checks == {
        "database": {"status": "unavailable"},
        "redis": {"status": "unavailable"},
        "smtp": {"status": "unavailable"},
        "model": {"status": "ok"},
    }
