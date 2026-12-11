"""Read-only checks against the local database; enabled explicitly."""

import asyncio
import os
import socket

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("KNOWOPS_RUN_DB_TESTS") != "1", reason="Set KNOWOPS_RUN_DB_TESTS=1"
    ),
]


def test_readiness_with_real_application_database_account():
    with TestClient(create_app()) as client:
        assert client.get("/health/live").status_code == 200
        response = client.get("/health/ready")
        assert response.status_code == 200, response.text
        assert response.json() == {"status": "ready", "checks": {"database": "up"}}


def test_real_connection_failure_keeps_application_alive():
    # Keep the real database running. Point a separate app instance at an unused local port.
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        unused_port = probe.getsockname()[1]
    settings = Settings().model_copy(update={"database_port": unused_port})
    with TestClient(create_app(settings)) as client:
        assert client.get("/health/live").status_code == 200
        response = client.get("/health/ready")
        assert response.status_code == 503
        assert response.json() == {"status": "not_ready", "checks": {"database": "down"}}


def test_application_role_has_no_database_admin_privileges():
    configuration = Settings()

    async def inspect():
        connection = await asyncpg.connect(
            host=configuration.database_host,
            port=configuration.database_port,
            user=configuration.database_user,
            password=configuration.database_password.get_secret_value(),
            database=configuration.database_name,
            timeout=3,
        )
        try:
            row = await connection.fetchrow(
                "SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls "
                "FROM pg_roles WHERE rolname = current_user"
            )
            assert row is not None
            assert not any(row.values())
        finally:
            await connection.close()

    asyncio.run(inspect())
