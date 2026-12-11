import asyncio
import importlib.util
import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from test_business_schema import schema_url as schema_url  # noqa: F401

from app.core.config import Settings
from app.main import create_app
from app.models import Conversation, Document, DocumentVersion, Message

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("KNOWOPS_RUN_DB_TESTS") != "1", reason="Requires local PostgreSQL"
    ),
]
PASSWORD = "auth-test-only-password"
spec = importlib.util.spec_from_file_location(
    "demo_seed", Path(__file__).resolve().parents[1] / "scripts/seed_demo.py"
)
demo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(demo)


def sql(url, statement, **params):
    async def execute():
        engine = create_async_engine(url, poolclass=NullPool, hide_parameters=True)
        try:
            async with engine.begin() as c:
                await c.execute(text(statement), params)
        finally:
            await engine.dispose()

    asyncio.run(execute())


@pytest.fixture(scope="module")
def seeded_url(schema_url):
    async def initialize():
        engine = create_async_engine(schema_url, poolclass=NullPool, hide_parameters=True)
        try:
            async with engine.begin() as c:
                await demo.seed(c, PASSWORD)
                await c.execute(
                    insert(Conversation).values(
                        id=demo.demo_id("private-chat"),
                        organization_id=demo.demo_id("org-a"),
                        owner_membership_id=demo.demo_id("member-wang"),
                        title="Private chat",
                    )
                )
                await c.execute(
                    insert(Message).values(
                        organization_id=demo.demo_id("org-a"),
                        conversation_id=demo.demo_id("private-chat"),
                        sender_membership_id=demo.demo_id("member-wang"),
                        role="user",
                        content="Private message",
                    )
                )
                await c.execute(
                    insert(Document).values(
                        id=demo.demo_id("document"),
                        organization_id=demo.demo_id("org-a"),
                        knowledge_base_id=demo.demo_id("kb-a-it"),
                        uploaded_by_membership_id=demo.demo_id("member-zhao"),
                        title="VPN guide",
                    )
                )
                await c.execute(
                    insert(DocumentVersion).values(
                        id=demo.demo_id("document-v1"),
                        organization_id=demo.demo_id("org-a"),
                        document_id=demo.demo_id("document"),
                        version_number=1,
                        status="ready",
                        filename="vpn.md",
                        storage_key="private/storage/vpn.md",
                        media_type="text/markdown",
                        size_bytes=100,
                        sha256="a" * 64,
                    )
                )
                await c.execute(
                    text("UPDATE knowops.documents SET current_version_id=:v WHERE id=:d"),
                    {"v": demo.demo_id("document-v1"), "d": demo.demo_id("document")},
                )
        finally:
            await engine.dispose()

    asyncio.run(initialize())
    return schema_url


@pytest.fixture
def client(seeded_url):
    config = Settings().model_copy(update={"database_name": seeded_url.database})
    with TestClient(create_app(config)) as c:
        yield c


def login(c, name="wang"):
    response = c.post(
        "/api/v1/auth/login", json={"email": name + "@knowops.example", "password": PASSWORD}
    )
    assert response.status_code == 200
    token = response.json()["access_token"]
    c.headers["Authorization"] = "Bearer " + token
    return token


def choose(c, org="a"):
    return c.post(
        "/api/v1/auth/select-organization",
        json={"organization_id": str(demo.demo_id("org-" + org))},
    )


def test_authentication_selection_and_logout(client):
    assert client.get("/api/v1/tickets").status_code == 401
    login(client)
    assert client.get("/api/v1/auth/me").json()["display_name"] == "王同学"
    assert client.get("/api/v1/tickets").status_code == 409
    assert len(client.get("/api/v1/organizations").json()) == 2
    assert choose(client).json()["roles"] == ["employee"]
    assert client.get("/api/v1/tickets").status_code == 200
    assert client.post("/api/v1/auth/logout").status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401


def test_wrong_password_and_validation_do_not_echo_credentials(client):
    wrong = client.post(
        "/api/v1/auth/login", json={"email": "wang@knowops.example", "password": "wrong"}
    )
    unknown = client.post(
        "/api/v1/auth/login", json={"email": "missing@knowops.example", "password": "wrong"}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    secret = "do-not-reflect" * 200
    response = client.post("/api/v1/auth/login", json={"email": "a@b", "password": secret})
    assert response.status_code == 422 and secret not in response.text


def test_organization_selection_requires_membership(client):
    login(client, "chen")
    assert choose(client, "b").status_code == 404
    assert client.get("/api/v1/tickets").status_code == 409


def test_organization_switch_reloads_roles_and_scopes(client):
    login(client)
    assert choose(client, "a").json()["roles"] == ["employee"]
    assert len(client.get("/api/v1/tickets").json()) == 1
    assert choose(client, "b").json()["roles"] == ["handler"]
    assert client.get("/api/v1/tickets").json() == []
    assert client.get("/api/v1/tickets/" + str(demo.demo_id("ticket-a"))).status_code == 404


def test_ticket_scope_and_admin_scope(client):
    login(client, "chen")
    choose(client)
    assert client.get("/api/v1/tickets").json() == []
    other = client.get("/api/v1/tickets/" + str(demo.demo_id("ticket-a")))
    absent = client.get("/api/v1/tickets/" + str(uuid.uuid4()))
    assert other.status_code == absent.status_code == 404 and other.json() == absent.json()
    assert client.get("/api/v1/members").status_code == 403
    login(client, "zhao")
    choose(client)
    assert len(client.get("/api/v1/tickets").json()) == 1
    assert client.get("/api/v1/members").status_code == 200
    assert client.get("/api/v1/tickets/" + str(demo.demo_id("ticket-b"))).status_code == 404


def test_admin_cannot_read_another_private_conversation_or_draft(client):
    login(client, "zhao")
    choose(client)
    for path in ("conversations/private-chat", "drafts/draft-a"):
        resource, key = path.split("/")
        assert client.get(f"/api/v1/{resource}/{demo.demo_id(key)}").status_code == 404
    assert (
        client.get(f"/api/v1/conversations/{demo.demo_id('private-chat')}/messages").status_code
        == 404
    )
    login(client)
    choose(client)
    assert (
        client.get(f"/api/v1/conversations/{demo.demo_id('private-chat')}/messages").json()[0][
            "content"
        ]
        == "Private message"
    )
    assert client.get(f"/api/v1/drafts/{demo.demo_id('draft-a')}").status_code == 200


def test_knowledge_role_grants_and_document_metadata(client):
    login(client)
    choose(client)
    assert len(client.get("/api/v1/knowledge-bases").json()) == 1
    assert client.get(f"/api/v1/knowledge-bases/{demo.demo_id('kb-a-private')}").status_code == 404
    response = client.get(f"/api/v1/documents/{demo.demo_id('document')}")
    assert response.status_code == 200 and "storage_key" not in response.text
    login(client, "zhao")
    choose(client)
    assert len(client.get("/api/v1/knowledge-bases").json()) == 2


def test_disabling_and_reenabling_user_does_not_restore_session(client, seeded_url):
    login(client, "chen")
    sql(
        seeded_url,
        "UPDATE knowops.users SET is_active=false WHERE id=:id",
        id=demo.demo_id("user-chen"),
    )
    try:
        assert client.get("/api/v1/auth/me").status_code == 401
    finally:
        sql(
            seeded_url,
            "UPDATE knowops.users SET is_active=true WHERE id=:id",
            id=demo.demo_id("user-chen"),
        )
    assert client.get("/api/v1/auth/me").status_code == 401


def test_membership_disable_revokes_selected_session(client, seeded_url):
    login(client, "chen")
    choose(client)
    sql(
        seeded_url,
        "UPDATE knowops.memberships SET is_active=false WHERE id=:id",
        id=demo.demo_id("member-chen"),
    )
    try:
        assert client.get("/api/v1/tickets").status_code == 401
    finally:
        sql(
            seeded_url,
            "UPDATE knowops.memberships SET is_active=true WHERE id=:id",
            id=demo.demo_id("member-chen"),
        )
    assert client.get("/api/v1/auth/me").status_code == 401


def test_expired_and_forged_sessions_are_rejected(client, seeded_url):
    token = login(client)
    sql(
        seeded_url,
        "UPDATE knowops.auth_sessions SET created_at=:start,expires_at=:expiry "
        "WHERE token_hash=:hash",
        start=datetime.now(UTC) - timedelta(hours=2),
        expiry=datetime.now(UTC) - timedelta(hours=1),
        hash=__import__("hashlib").sha256(token.encode()).hexdigest(),
    )
    assert client.get("/api/v1/auth/me").status_code == 401
    client.headers["Authorization"] = "Bearer " + "x" * 64
    assert client.get("/api/v1/auth/me").status_code == 401


def test_login_throttle(client):
    for _ in range(10):
        assert (
            client.post(
                "/api/v1/auth/login", json={"email": "missing@knowops.example", "password": "wrong"}
            ).status_code
            == 401
        )
    assert (
        client.post(
            "/api/v1/auth/login", json={"email": "missing@knowops.example", "password": "wrong"}
        ).status_code
        == 429
    )


def test_changed_roles_apply_to_existing_session(client, seeded_url):
    login(client, "zhao")
    choose(client)
    role_id = demo.demo_id("role-zhao")
    sql(seeded_url, "UPDATE knowops.membership_roles SET role='employee' WHERE id=:id", id=role_id)
    try:
        assert client.get("/api/v1/members").status_code == 403
        assert len(client.get("/api/v1/knowledge-bases").json()) == 1
    finally:
        sql(seeded_url, "UPDATE knowops.membership_roles SET role='admin' WHERE id=:id", id=role_id)
    assert client.get("/api/v1/members").status_code == 200


def test_removed_document_is_no_longer_visible(client, seeded_url):
    login(client)
    choose(client)
    doc_id = demo.demo_id("document")
    sql(
        seeded_url,
        "UPDATE knowops.documents SET is_removed=true,removed_at=now() WHERE id=:id",
        id=doc_id,
    )
    try:
        assert client.get(f"/api/v1/documents/{doc_id}").status_code == 404
        assert client.get("/api/v1/documents").json() == []
    finally:
        sql(
            seeded_url,
            "UPDATE knowops.documents SET is_removed=false,removed_at=NULL WHERE id=:id",
            id=doc_id,
        )


def test_handler_sees_only_assigned_or_own_tickets(client, seeded_url):
    ticket_id = demo.demo_id("ticket-a")
    sql(
        seeded_url,
        "UPDATE knowops.tickets SET assigned_to_membership_id=:handler,version=version+1 "
        "WHERE id=:id",
        handler=demo.demo_id("member-li"),
        id=ticket_id,
    )
    try:
        login(client, "li")
        choose(client)
        assert client.get(f"/api/v1/tickets/{ticket_id}").status_code == 200
        login(client, "zhou")
        choose(client)
        assert client.get(f"/api/v1/tickets/{ticket_id}").status_code == 404
        assert client.get("/api/v1/tickets").json() == []
    finally:
        sql(
            seeded_url,
            "UPDATE knowops.tickets SET assigned_to_membership_id=NULL,version=version+1 "
            "WHERE id=:id",
            id=ticket_id,
        )


def test_organization_disable_revokes_session_permanently(client, seeded_url):
    login(client)
    choose(client, "b")
    org_id = demo.demo_id("org-b")
    sql(seeded_url, "UPDATE knowops.organizations SET is_active=false WHERE id=:id", id=org_id)
    try:
        assert client.get("/api/v1/tickets").status_code == 401
    finally:
        sql(seeded_url, "UPDATE knowops.organizations SET is_active=true WHERE id=:id", id=org_id)
    assert client.get("/api/v1/auth/me").status_code == 401


def test_password_change_revokes_existing_session(client, seeded_url):
    login(client, "chen")
    user_id = demo.demo_id("user-chen")
    new_hash = demo.PasswordHash.recommended().hash("changed-test-only-password")
    original_hash = demo.PasswordHash.recommended().hash(PASSWORD)
    sql(
        seeded_url,
        "UPDATE knowops.users SET password_hash=:hash WHERE id=:id",
        hash=new_hash,
        id=user_id,
    )
    try:
        assert client.get("/api/v1/auth/me").status_code == 401
    finally:
        sql(
            seeded_url,
            "UPDATE knowops.users SET password_hash=:hash WHERE id=:id",
            hash=original_hash,
            id=user_id,
        )
    assert client.get("/api/v1/auth/me").status_code == 401
