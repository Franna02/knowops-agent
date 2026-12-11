import io
import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from PIL import Image
from test_auth_access import schema_url as schema_url  # noqa: F401
from test_auth_access import seeded_url as seeded_url  # noqa: F401
from test_auth_access import sql
from test_ticket_workflow import actor as actor  # noqa: F401
from test_ticket_workflow import assigned, create, parallel, payload, scalar

from app.core.config import PROJECT_ROOT, Settings
from app.main import create_app
from app.services import tickets as ticket_service

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("KNOWOPS_RUN_DB_TESTS") != "1", reason="Requires local PostgreSQL"
    ),
]


@pytest.fixture
def api(seeded_url):
    base = (PROJECT_ROOT / ".local-tmp").resolve()
    base.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix="files-test-", dir=base) as name:
        directory = Path(name).resolve()
        assert directory.parent == base
        settings = Settings().model_copy(
            update={"database_name": seeded_url.database, "upload_root": directory / "private"}
        )
        with TestClient(create_app(settings)) as client:
            yield client


def image_bytes(format="PNG"):
    buffer = io.BytesIO()
    Image.new("RGB", (12, 12), "#215c4c").save(buffer, format=format)
    return buffer.getvalue()


def upload(api, actor):
    response = api.post(
        "/api/v1/uploads?filename=evidence.png",
        headers={**actor(), "Content-Type": "image/png"},
        content=image_bytes(),
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_real_image_upload_and_authorized_download(api, actor):
    file = upload(api, actor)
    assert "storage_key" not in file and "sha256" not in file
    content = api.get(f"/api/v1/uploads/{file['id']}/content", headers=actor())
    assert content.status_code == 200 and content.content == image_bytes()
    assert "attachment" in content.headers["content-disposition"]
    assert content.headers["x-content-type-options"] == "nosniff"
    assert api.get(f"/api/v1/uploads/{file['id']}", headers=actor("chen")).status_code == 404
    assert (
        api.get(f"/api/v1/uploads/{file['id']}/content", headers=actor("zhao")).status_code == 404
    )
    body = payload(attachment_ids=[file["id"]])
    ticket = create(api, actor, body)
    attachments = api.get(f"/api/v1/tickets/{ticket['id']}/attachments", headers=actor()).json()
    assert len(attachments) == 1 and attachments[0]["filename"] == "evidence.png"
    path = f"/api/v1/tickets/{ticket['id']}/attachments/{attachments[0]['id']}/content"
    assert api.get(path, headers=actor("zhao")).content == image_bytes()
    for name, org in (("chen", "a"), ("li", "a"), ("zheng", "b")):
        assert api.get(path, headers=actor(name, org)).status_code == 404
    assert api.get(path).status_code == 401


@pytest.mark.parametrize(
    "filename,mime,data,code",
    [
        ("fake.png", "image/png", b"<svg>not an image</svg>", 422),
        ("wrong.jpg", "image/png", image_bytes(), 422),
        ("wrong.png", "image/jpeg", image_bytes(), 422),
        ("../path.png", "image/png", image_bytes(), 422),
        ("empty.png", "image/png", b"", 413),
        ("huge.png", "image/png", b"x" * (5 * 1024 * 1024 + 1), 413),
    ],
)
def test_invalid_upload_rejected(api, actor, filename, mime, data, code):
    response = api.post(
        "/api/v1/uploads",
        params={"filename": filename},
        headers={**actor(), "Content-Type": mime},
        content=data,
    )
    assert response.status_code == code


def test_attachment_claim_limit_ownership_replay_and_reuse(api, actor):
    file = upload(api, actor)
    assert (
        api.post(
            "/api/v1/tickets", headers=actor("chen"), json=payload(attachment_ids=[file["id"]])
        ).status_code
        == 404
    )
    assert (
        api.post(
            "/api/v1/tickets", headers=actor(), json=payload(attachment_ids=[file["id"]] * 2)
        ).status_code
        == 422
    )
    assert (
        api.post(
            "/api/v1/tickets",
            headers=actor(),
            json=payload(attachment_ids=[str(uuid.uuid4()) for _ in range(4)]),
        ).status_code
        == 422
    )
    body = payload(attachment_ids=[file["id"]])
    ticket = create(api, actor, body)
    replay = api.post("/api/v1/tickets", headers=actor(), json=body)
    assert replay.status_code == 200 and replay.json()["id"] == ticket["id"]
    assert (
        api.post(
            "/api/v1/tickets", headers=actor(), json=payload(attachment_ids=[file["id"]])
        ).status_code
        == 409
    )


def test_expired_staging_upload_cannot_be_claimed(api, actor, seeded_url):
    file = upload(api, actor)
    sql(
        seeded_url,
        "UPDATE knowops.uploaded_files SET expires_at=:expiry WHERE id=:id",
        expiry=datetime.now(UTC) - timedelta(seconds=1),
        id=uuid.UUID(file["id"]),
    )
    assert (
        api.post(
            "/api/v1/tickets", headers=actor(), json=payload(attachment_ids=[file["id"]])
        ).status_code
        == 409
    )


def test_concurrent_submission_with_same_upload_remains_idempotent(api, actor):
    file = upload(api, actor)
    body = payload(attachment_ids=[file["id"]])
    headers = actor()

    def send():
        return api.post("/api/v1/tickets", headers=headers, json=body)

    results = parallel(send, send)
    assert sorted(row.status_code for row in results) == [200, 201]
    assert results[0].json()["id"] == results[1].json()["id"]


def members(api, actor):
    response = api.get("/api/v1/members", headers=actor("zhao"))
    assert response.status_code == 200
    return {member["email"].split("@")[0]: member for member in response.json()}


def change(api, actor, member, roles=None, active=True, headers=None):
    return api.patch(
        "/api/v1/members/" + member["id"],
        headers=headers or actor("zhao"),
        json={
            "expected_version": member["version"],
            "roles": roles or member["roles"],
            "is_active": active,
        },
    )


def invitation(api, actor, email=None, roles=None):
    response = api.post(
        "/api/v1/member-invitations",
        headers=actor("zhao"),
        json={"email": email or uuid.uuid4().hex + "@example.test", "roles": roles or ["employee"]},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_member_management_role_version_and_immediate_session_revoke(api, actor):
    member = members(api, actor)["chen"]
    chen = actor("chen")
    changed = change(api, actor, member, roles=["employee", "handler"])
    assert changed.status_code == 200
    assert changed.json()["version"] == member["version"] + 1
    assert api.get("/api/v1/auth/context", headers=chen).json()["roles"] == ["employee", "handler"]
    assert change(api, actor, member, active=False).status_code == 409
    disabled = change(api, actor, changed.json(), active=False)
    assert disabled.status_code == 200
    assert api.get("/api/v1/auth/me", headers=chen).status_code == 401
    enabled = change(api, actor, disabled.json(), roles=["employee"], active=True)
    assert enabled.status_code == 200
    assert api.get("/api/v1/auth/me", headers=chen).status_code == 401


def test_last_admin_and_open_handler_guards(api, actor):
    people = members(api, actor)
    assert change(api, actor, people["zhao"], active=False).status_code == 409
    assert change(api, actor, people["zhao"], roles=["employee"]).status_code == 409
    assigned(api, actor)
    li = members(api, actor)["li"]
    assert change(api, actor, li, active=False).status_code == 409
    assert change(api, actor, li, roles=["employee"]).status_code == 409


def test_non_admin_and_cross_org_member_write_denied(api, actor):
    member = members(api, actor)["wang"]
    assert change(api, actor, member, roles=["admin"], headers=actor()).status_code == 403
    assert (
        change(api, actor, member, roles=["admin"], headers=actor("zheng", "b")).status_code == 404
    )


def test_invitation_registration_is_one_time_and_audited(api, actor, seeded_url):
    invite = invitation(api, actor)
    inspected = api.post("/api/v1/invitations/inspect", json={"token": invite["token"]})
    assert inspected.status_code == 200 and not inspected.json()["existing_account"]
    accepted = api.post(
        "/api/v1/invitations/accept",
        json={
            "token": invite["token"],
            "display_name": "Test invitee",
            "password": "test-invite-password",
        },
    )
    assert accepted.status_code == 200, accepted.text
    headers = {"Authorization": "Bearer " + accepted.json()["access_token"]}
    assert api.get("/api/v1/auth/context", headers=headers).json()["roles"] == ["employee"]
    assert (
        api.post("/api/v1/invitations/inspect", json={"token": invite["token"]}).status_code == 404
    )
    assert (
        api.post(
            "/api/v1/invitations/accept",
            json={
                "token": invite["token"],
                "display_name": "Test",
                "password": "test-invite-password",
            },
        ).status_code
        == 404
    )
    assert "token" not in str(api.get("/api/v1/member-invitations", headers=actor("zhao")).json())
    assert (
        scalar(
            seeded_url,
            "SELECT count(*) FROM knowops.audit_events "
            "WHERE action='member.joined' AND details->>'invitation_id'=:id",
            id=invite["id"],
        )
        == 1
    )


def test_existing_account_invitation_requires_matching_authenticated_user(api, actor):
    invite = invitation(api, actor, "sun@knowops.example")
    assert (
        api.post(
            "/api/v1/invitations/accept",
            json={
                "token": invite["token"],
                "display_name": "Forged",
                "password": "forged-password",
            },
        ).status_code
        == 403
    )
    assert (
        api.post(
            "/api/v1/invitations/accept", headers=actor(), json={"token": invite["token"]}
        ).status_code
        == 403
    )
    response = api.post(
        "/api/v1/invitations/accept", headers=actor("sun", "b"), json={"token": invite["token"]}
    )
    assert response.status_code == 200


def test_revoked_expired_and_forged_invites_do_not_join(api, actor, seeded_url):
    invite = invitation(api, actor)
    assert (
        api.post(
            f"/api/v1/member-invitations/{invite['id']}/revoke", headers=actor("zhao")
        ).status_code
        == 204
    )
    assert (
        api.post("/api/v1/invitations/inspect", json={"token": invite["token"]}).status_code == 404
    )
    expired = invitation(api, actor)
    sql(
        seeded_url,
        "UPDATE knowops.member_invitations SET expires_at=:date WHERE id=:id",
        date=datetime.now(UTC) - timedelta(seconds=1),
        id=uuid.UUID(expired["id"]),
    )
    for token in (expired["token"], "x" * 64):
        assert api.post("/api/v1/invitations/inspect", json={"token": token}).status_code == 404


def test_two_admins_cannot_concurrently_disable_themselves(api, actor):
    invite = invitation(api, actor, roles=["admin"])
    response = api.post(
        "/api/v1/invitations/accept",
        json={
            "token": invite["token"],
            "display_name": "Second admin",
            "password": "second-admin-password",
        },
    )
    assert response.status_code == 200
    second_headers = {"Authorization": "Bearer " + response.json()["access_token"]}
    people = members(api, actor)
    first, second = people["zhao"], people[invite["email"].split("@")[0]]
    first_headers = actor("zhao")
    results = parallel(
        lambda: change(api, actor, first, active=False, headers=first_headers),
        lambda: change(api, actor, second, active=False, headers=second_headers),
    )
    assert sorted(row.status_code for row in results) == [200, 409]
    # Restore the disabled member using the surviving administrator for later module tests.
    survivor = second_headers if results[0].status_code == 200 else first_headers
    disabled = results[0].json() if results[0].status_code == 200 else results[1].json()
    assert change(api, actor, disabled, active=True, headers=survivor).status_code == 200


def test_assignment_and_deactivation_cannot_leave_inactive_assignee(api, actor):
    ticket = create(api, actor)
    member = members(api, actor)["zhou"]
    headers = actor("zhao")
    results = parallel(
        lambda: api.post(
            f"/api/v1/tickets/{ticket['id']}/assign",
            headers=headers,
            json={"expected_version": ticket["version"], "assigned_to_membership_id": member["id"]},
        ),
        lambda: change(api, actor, member, active=False, headers=headers),
    )
    assert tuple(row.status_code for row in results) in {(200, 409), (404, 200)}
    if results[1].status_code == 200:
        assert (
            change(api, actor, results[1].json(), active=True, headers=headers).status_code == 200
        )


def test_disable_is_limited_to_current_organization(api, actor):
    a, b = actor(), actor("wang", "b")
    member = members(api, actor)["wang"]
    disabled = change(api, actor, member, active=False)
    assert disabled.status_code == 200
    try:
        assert api.get("/api/v1/auth/me", headers=a).status_code == 401
        assert api.get("/api/v1/auth/me", headers=b).status_code == 200
    finally:
        assert change(api, actor, disabled.json(), active=True).status_code == 200


def test_attachment_creation_failure_rolls_back_claim(api, actor, seeded_url, monkeypatch):
    file = upload(api, actor)
    original = ticket_service.record

    async def fail(*args, **kwargs):
        await original(*args, **kwargs)
        raise HTTPException(503, "Test-only failure")

    body = payload(attachment_ids=[file["id"]])
    with monkeypatch.context() as patch:
        patch.setattr(ticket_service, "record", fail)
        assert api.post("/api/v1/tickets", headers=actor(), json=body).status_code == 503
    assert (
        scalar(
            seeded_url,
            "SELECT ticket_id FROM knowops.uploaded_files WHERE id=:id",
            id=uuid.UUID(file["id"]),
        )
        is None
    )
    assert create(api, actor, body)["status"] == "pending"


def test_concurrent_invitation_acceptance_only_creates_one_member(api, actor, seeded_url):
    invite = invitation(api, actor)

    def accept():
        return api.post(
            "/api/v1/invitations/accept",
            json={
                "token": invite["token"],
                "display_name": "Concurrent user",
                "password": "concurrent-test-password",
            },
        )

    results = parallel(accept, accept)
    assert sorted(row.status_code for row in results) == [200, 404]
    assert (
        scalar(
            seeded_url,
            "SELECT count(*) FROM knowops.memberships m "
            "JOIN knowops.users u ON u.id=m.user_id WHERE u.email=:email",
            email=invite["email"],
        )
        == 1
    )
