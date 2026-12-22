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
