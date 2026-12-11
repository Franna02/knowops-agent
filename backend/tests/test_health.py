import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.db.session import Database
from app.main import create_app


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None, database_password="test-password-not-a-real-secret")


def test_liveness_never_queries_database(monkeypatch, settings):
    probe = AsyncMock(side_effect=AssertionError("Liveness must not query the database"))
    monkeypatch.setattr(Database, "check_connection", probe)
    close = AsyncMock()
    monkeypatch.setattr(Database, "close", close)
    with TestClient(create_app(settings)) as client:
        response = client.get("/health/live")
        assert response.status_code == 200
        assert response.json() == {"status": "alive"}
        assert response.headers["cache-control"] == "no-store"
    probe.assert_not_awaited()
    close.assert_awaited_once()


def test_readiness_reports_success(monkeypatch, settings):
    probe = AsyncMock(return_value=True)
    monkeypatch.setattr(Database, "check_connection", probe)
    with TestClient(create_app(settings)) as client:
        response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"database": "up"}}
    assert response.headers["cache-control"] == "no-store"
    probe.assert_awaited_once()


@pytest.mark.parametrize(
    "error",
    [
        TimeoutError(),
        ConnectionRefusedError(),
        OperationalError("SELECT 1", {}, Exception("private-password-in-driver-error")),
    ],
)
def test_readiness_failure_does_not_break_liveness(monkeypatch, settings, caplog, error):
    monkeypatch.setattr(Database, "check_connection", AsyncMock(side_effect=error))
    with caplog.at_level(logging.WARNING), TestClient(create_app(settings)) as client:
        response = client.get("/health/ready")
        assert client.get("/health/live").status_code == 200
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready", "checks": {"database": "down"}}
    assert response.headers["cache-control"] == "no-store"
    assert "private-password-in-driver-error" not in response.text + caplog.text


def test_unexpected_programming_error_is_not_disguised_as_database_downtime(monkeypatch, settings):
    monkeypatch.setattr(Database, "check_connection", AsyncMock(side_effect=ValueError("bug")))
    with TestClient(create_app(settings)) as client, pytest.raises(ValueError, match="bug"):
        client.get("/health/ready")


def test_readiness_timeout_covers_pool_checkout(settings):
    database = Database(settings.model_copy(update={"readiness_timeout": 0.02}))

    class WaitingConnection:
        async def __aenter__(self):
            await asyncio.sleep(10)

        async def __aexit__(self, *_):
            return False

    # Exercise the real timeout boundary before a connection becomes available.
    original_engine = database.engine
    database.engine = SimpleNamespace(connect=WaitingConnection, dispose=AsyncMock())

    async def run():
        try:
            with pytest.raises(TimeoutError):
                await database.check_connection()
        finally:
            await database.close()
            await original_engine.dispose()

    asyncio.run(run())


def test_password_is_encoded_and_not_present_in_settings_repr():
    password = "only-test@:/+%"
    configuration = Settings(_env_file=None, database_password=password)
    assert configuration.database_url.password == password
    assert password not in repr(configuration)
    assert password not in str(configuration.database_url)


def test_openapi_documents_readiness_failure(settings):
    schema = create_app(settings).openapi()
    assert "503" in schema["paths"]["/health/ready"]["get"]["responses"]
