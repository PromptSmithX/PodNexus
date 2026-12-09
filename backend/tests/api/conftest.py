import pytest
from fastapi.testclient import TestClient

from app.api.main import create_app
from app.db import get_session

from .factories import Factory


@pytest.fixture(autouse=True)
def api_environment(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("API_KEYS", "")
    monkeypatch.setenv("DEV_DEMO_ROLE", "researcher")
    monkeypatch.setenv("FRONTEND_ORIGIN", "http://localhost:3000")


@pytest.fixture
def factory(db_session):
    return Factory(db_session)


@pytest.fixture
def api_app(db_session):
    app = create_app()
    app.dependency_overrides[get_session] = lambda: db_session
    return app


@pytest.fixture
def client(api_app):
    with TestClient(api_app, raise_server_exceptions=False) as client:
        yield client
