"""Real PostgreSQL workflow, authorization, rollback and concurrent commands."""

import asyncio
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from test_auth_access import PASSWORD, demo
from test_auth_access import schema_url as schema_url  # noqa: F401
from test_auth_access import seeded_url as seeded_url  # noqa: F401

from app.core.config import Settings
from app.main import create_app
from app.services import tickets as service

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("KNOWOPS_RUN_DB_TESTS") != "1", reason="Requires local PostgreSQL"
    ),
]


@pytest.fixture
def api(seeded_url):
    config = Settings().model_copy(update={"database_name": seeded_url.database})
    with TestClient(create_app(config)) as client:
        yield client


@pytest.fixture
def actor(api):
    cache = {}

    def headers(name="wang", org="a"):
        key = (name, org)
        if key not in cache:
            response = api.post(
                "/api/v1/auth/login",
                json={"email": name + "@knowops.example", "password": PASSWORD},
            )
            assert response.status_code == 200
            cache[key] = {"Authorization": "Bearer " + response.json()["access_token"]}
            chosen = api.post(
                "/api/v1/auth/select-organization",
                headers=cache[key],
                json={"organization_id": str(demo.demo_id("org-" + org))},
            )
            assert chosen.status_code == 200
        return cache[key]

    return headers


def payload(**changes):
    return {
        "submission_key": str(uuid.uuid4()),
        "title": "VPN permission request",
        "description": "VPN is unavailable after restarting the client and signing in again.",
        "category": "vpn",
        "impact": "individual",
        **changes,
    }


def create(api, actor, body=None):
    response = api.post("/api/v1/tickets", headers=actor(), json=body or payload())
    assert response.status_code == 201, response.text
    return response.json()


def command(api, actor, ticket, action, name="zhao", **extra):
    return api.post(
        f"/api/v1/tickets/{ticket['id']}/{action}",
        headers=actor(name),
        json={"expected_version": ticket["version"], **extra},
    )


def assigned(api, actor):
    ticket = create(api, actor)
    response = command(
        api, actor, ticket, "assign", assigned_to_membership_id=str(demo.demo_id("member-li"))
    )
    assert response.status_code == 200, response.text
    return response.json()


def progressing(api, actor):
    response = command(api, actor, assigned(api, actor), "start", "li")
    assert response.status_code == 200, response.text
    return response.json()


def resolved(api, actor):
    response = command(
        api, actor, progressing(api, actor), "resolve", "li", resolution="VPN permission restored."
    )
    assert response.status_code == 200, response.text
    return response.json()


def history(api, actor, ticket):
    return api.get(f"/api/v1/tickets/{ticket['id']}/events", headers=actor()).json()


def scalar(url, statement, **params):
    async def execute():
        engine = create_async_engine(url, poolclass=NullPool, hide_parameters=True)
        try:
            async with engine.connect() as connection:
                return await connection.scalar(text(statement), params)
        finally:
            await engine.dispose()

    return asyncio.run(execute())


def parallel(first, second):
    barrier = Barrier(2)

    def invoke(call):
        barrier.wait(timeout=5)
        return call()

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(invoke, call) for call in (first, second)]
        return [future.result(timeout=15) for future in futures]


def test_form_create_is_server_owned_and_idempotent(api, actor, seeded_url):
    body = payload(title="  VPN permission request  ")
    ticket = create(api, actor, body)
    assert ticket["status"] == "pending" and ticket["version"] == 1
    assert ticket["assigned_to_membership_id"] is None and ticket["priority"] == "medium"
    assert ticket["submitted_by_membership_id"] == str(demo.demo_id("member-wang"))
    assert ticket["title"] == body["title"].strip()
    replay = api.post("/api/v1/tickets", headers=actor(), json=body)
    assert replay.status_code == 200 and replay.json()["id"] == ticket["id"]
    assert replay.headers["Idempotency-Replayed"] == "true"
    assert len(history(api, actor, ticket)) == 1
    assert "submission_fingerprint" not in str(history(api, actor, ticket))
    assert (
        scalar(
            seeded_url,
            "SELECT count(*) FROM knowops.audit_events WHERE resource_id=:id",
            id=uuid.UUID(ticket["id"]),
        )
        == 1
    )
    found = api.get(f"/api/v1/tickets/submissions/{body['submission_key']}", headers=actor())
    assert found.status_code == 200 and found.json()["id"] == ticket["id"]
    assert (
        api.get(
            f"/api/v1/tickets/submissions/{body['submission_key']}", headers=actor("chen")
        ).status_code
        == 404
    )


def test_reusing_submission_key_for_different_content_conflicts(api, actor):
    body = payload()
    ticket = create(api, actor, body)
    response = api.post("/api/v1/tickets", headers=actor(), json={**body, "priority": "high"})
    assert response.status_code == 409
    assert len(history(api, actor, ticket)) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"title": "    "},
        {"description": "too short"},
        {"category": "invalid"},
        {"impact": "invalid"},
        {"priority": "urgent"},
        {"status": "closed"},
        {"organization_id": str(uuid.uuid4())},
        {"submitted_by_membership_id": str(uuid.uuid4())},
        {"attachments": [{"storage_key": "forged/file"}]},
        {"source": "agent"},
    ],
)
def test_invalid_and_forged_form_fields_are_rejected(api, actor, change):
    assert api.post("/api/v1/tickets", headers=actor(), json=payload(**change)).status_code == 422


def test_assignment_requires_admin_and_valid_same_org_handler(api, actor):
    ticket = create(api, actor)
    assert (
        command(
            api,
            actor,
            ticket,
            "assign",
            "wang",
            assigned_to_membership_id=str(demo.demo_id("member-li")),
        ).status_code
        == 403
    )
    for name in ("chen", "wang-b"):
        assert (
            command(
                api,
                actor,
                ticket,
                "assign",
                assigned_to_membership_id=str(demo.demo_id("member-" + name)),
            ).status_code
            == 404
        )
    options = api.get("/api/v1/ticket-handlers", headers=actor("zhao"))
    assert options.status_code == 200
    assert {r["membership_id"] for r in options.json()} == {
        str(demo.demo_id("member-li")),
        str(demo.demo_id("member-zhou")),
    }
    assert api.get("/api/v1/ticket-handlers", headers=actor()).status_code == 403
    assert len(history(api, actor, ticket)) == 1


def test_start_requires_assignee_and_assignment_preserves_pending(api, actor):
    ticket = create(api, actor)
    assert command(api, actor, ticket, "start").status_code == 409
    assignment = command(
        api, actor, ticket, "assign", assigned_to_membership_id=str(demo.demo_id("member-li"))
    ).json()
    assert assignment["status"] == "pending" and assignment["version"] == 2
    assert command(api, actor, assignment, "start", "zhou").status_code == 404
    started = command(api, actor, assignment, "start", "li")
    assert started.status_code == 200 and started.json()["status"] == "in_progress"
    assert started.json()["version"] == 3


def test_reply_resolve_and_only_submitter_can_close(api, actor, seeded_url):
    ticket = progressing(api, actor)
    response = command(api, actor, ticket, "comments", "li", content="Please retry VPN login.")
    assert response.status_code == 201
    ticket = response.json()["ticket"]
    assert ticket["version"] == 4 and ticket["status"] == "in_progress"
    assert response.json()["comment"]["author_membership_id"] == str(demo.demo_id("member-li"))
    assert command(api, actor, ticket, "resolve", "li", resolution="123456789").status_code == 422
    response = command(api, actor, ticket, "resolve", "li", resolution="VPN access is restored.")
    assert response.status_code == 200
    ticket = response.json()
    assert ticket["status"] == "resolved" and ticket["resolved_at"] is not None
    for name in ("li", "zhao"):
        assert command(api, actor, ticket, "close", name).status_code == 403
    assert command(api, actor, ticket, "close", "chen").status_code == 404
    response = command(api, actor, ticket, "close", "wang")
    assert response.status_code == 200
    ticket = response.json()
    assert ticket["status"] == "closed" and ticket["closed_at"] is not None
    events = history(api, actor, ticket)
    assert [e["event_type"] for e in events] == [
        "created",
        "assigned",
        "start",
        "commented",
        "resolve",
        "close",
    ]
    assert scalar(
        seeded_url,
        "SELECT count(*) FROM knowops.audit_events WHERE resource_id=:id",
        id=uuid.UUID(ticket["id"]),
    ) == len(events)
    comments = api.get(f"/api/v1/tickets/{ticket['id']}/comments", headers=actor()).json()
    assert len(comments) == 1 and comments[0]["content"] == "Please retry VPN login."


def test_closed_ticket_rejects_all_commands_without_success_history(api, actor):
    ticket = command(api, actor, resolved(api, actor), "close", "wang").json()
    count = len(history(api, actor, ticket))
    commands = [
        ("start", "li", {}),
        ("resolve", "li", {"resolution": "Another resolution attempt."}),
        ("reopen", "wang", {"reason": "VPN is still unavailable."}),
        ("close", "wang", {}),
        ("comments", "wang", {"content": "Cannot add this reply."}),
        (
            "assign",
            "zhao",
            {
                "assigned_to_membership_id": str(demo.demo_id("member-zhou")),
                "reason": "Transfer to network team.",
            },
        ),
    ]
    for action, name, extra in commands:
        assert command(api, actor, ticket, action, name, **extra).status_code == 409
    assert (
        api.patch(
            f"/api/v1/tickets/{ticket['id']}/classification",
            headers=actor("zhao"),
            json={"expected_version": ticket["version"], "priority": "high"},
        ).status_code
        == 409
    )
    assert len(history(api, actor, ticket)) == count


def test_reopen_and_reassign_remove_previous_handler_access(api, actor):
    ticket = resolved(api, actor)
    assert command(api, actor, ticket, "reopen", "wang", reason="oops").status_code == 422
    reopened = command(
        api, actor, ticket, "reopen", "wang", reason="VPN fails again after reconnect."
    )
    assert reopened.status_code == 200
    ticket = reopened.json()
    assert ticket["status"] == "in_progress" and ticket["resolved_at"] is None
    assert ticket["assigned_to_membership_id"] == str(demo.demo_id("member-li"))
    assert (
        command(
            api, actor, ticket, "assign", assigned_to_membership_id=str(demo.demo_id("member-zhou"))
        ).status_code
        == 422
    )
    reassigned = command(
        api,
        actor,
        ticket,
        "assign",
        assigned_to_membership_id=str(demo.demo_id("member-zhou")),
        reason="Transfer for network diagnosis.",
    )
    assert reassigned.status_code == 200 and reassigned.json()["status"] == "in_progress"
    ticket = reassigned.json()
    assert (
        command(
            api, actor, ticket, "resolve", "li", resolution="Previous handler response."
        ).status_code
        == 404
    )
    assert (
        command(
            api, actor, ticket, "resolve", "zhou", resolution="Network configuration repaired."
        ).status_code
        == 200
    )
    event = next(e for e in history(api, actor, ticket) if e["event_type"] == "reassigned")
    assert event["details"]["reason"] == "Transfer for network diagnosis."
    results = [
        e["details"]["resolution"]
        for e in history(api, actor, ticket)
        if e["event_type"] == "resolve"
    ]
    assert results == ["VPN permission restored.", "Network configuration repaired."]


def test_illegal_transitions_and_admin_processing(api, actor):
    ticket = assigned(api, actor)
    assert (
        command(
            api, actor, ticket, "resolve", "li", resolution="Cannot resolve pending ticket."
        ).status_code
        == 409
    )
    assert command(api, actor, ticket, "close", "wang").status_code == 409
    assert (
        command(
            api, actor, ticket, "reopen", "wang", reason="Cannot reopen pending ticket."
        ).status_code
        == 409
    )
    ticket = command(api, actor, ticket, "start", "zhao").json()
    assert ticket["status"] == "in_progress"
    assert command(api, actor, ticket, "start", "li").status_code == 409
    ticket = command(
        api, actor, ticket, "resolve", "zhao", resolution="Administrator verified VPN access."
    ).json()
    assert ticket["status"] == "resolved"
    assert (
        command(
            api,
            actor,
            ticket,
            "assign",
            assigned_to_membership_id=str(demo.demo_id("member-zhou")),
            reason="Cannot reassign resolved ticket.",
        ).status_code
        == 409
    )
    assert command(api, actor, ticket, "close", "zhao").status_code == 403


def test_write_requires_login_organization_and_integer_version(api, actor):
    assert api.post("/api/v1/tickets", json=payload()).status_code == 401
    response = api.post(
        "/api/v1/auth/login", json={"email": "wang@knowops.example", "password": PASSWORD}
    )
    unselected = {"Authorization": "Bearer " + response.json()["access_token"]}
    assert api.post("/api/v1/tickets", headers=unselected, json=payload()).status_code == 409
    ticket = create(api, actor)
    path = f"/api/v1/tickets/{ticket['id']}/comments"
    for version in (None, True, "1", 0):
        assert (
            api.post(
                path, headers=actor(), json={"expected_version": version, "content": "reply"}
            ).status_code
            == 422
        )
    assert command(api, actor, ticket, "comments", "wang", content="   ").status_code == 422
    assert len(history(api, actor, ticket)) == 1


def test_classification_permissions_and_original_form_replay(api, actor):
    body = payload()
    ticket = create(api, actor, body)
    path = f"/api/v1/tickets/{ticket['id']}/classification"
    assert (
        api.patch(
            path, headers=actor(), json={"expected_version": 1, "priority": "high"}
        ).status_code
        == 403
    )
    ticket = command(
        api, actor, ticket, "assign", assigned_to_membership_id=str(demo.demo_id("member-li"))
    ).json()
    assert (
        api.patch(
            path,
            headers=actor("li"),
            json={"expected_version": ticket["version"], "priority": "high"},
        ).status_code
        == 409
    )
    ticket = command(api, actor, ticket, "start", "li").json()
    changed = api.patch(
        path,
        headers=actor("li"),
        json={"expected_version": ticket["version"], "priority": "high", "category": "network"},
    )
    assert changed.status_code == 200 and changed.json()["priority"] == "high"
    replay = api.post("/api/v1/tickets", headers=actor(), json=body)
    assert replay.status_code == 200 and replay.json()["id"] == ticket["id"]
    assert replay.json()["priority"] == "high"


def test_cross_org_and_other_owner_cannot_read_or_mutate(api, actor):
    ticket = progressing(api, actor)
    for name, org in (("chen", "a"), ("sun", "b"), ("zheng", "b")):
        headers = actor(name, org)
        base = f"/api/v1/tickets/{ticket['id']}"
        for suffix in ("", "/comments", "/events"):
            assert api.get(base + suffix, headers=headers).status_code == 404
        assert (
            api.post(
                base + "/comments",
                headers=headers,
                json={"expected_version": ticket["version"], "content": "forged"},
            ).status_code
            == 404
        )
        assert (
            api.post(
                base + "/resolve",
                headers=headers,
                json={
                    "expected_version": ticket["version"],
                    "resolution": "Forged resolution result.",
                },
            ).status_code
            == 404
        )


def test_stale_version_never_writes_reply_or_event(api, actor):
    ticket = progressing(api, actor)
    assert (
        command(
            api, actor, ticket, "comments", "wang", content="Additional diagnostic information."
        ).status_code
        == 201
    )
    before = history(api, actor, ticket)
    assert (
        command(
            api, actor, ticket, "comments", "li", content="Stale reply should not be saved."
        ).status_code
        == 409
    )
    assert (
        command(
            api, actor, ticket, "resolve", "li", resolution="Stale resolution should fail."
        ).status_code
        == 409
    )
    assert history(api, actor, ticket) == before
    assert len(api.get(f"/api/v1/tickets/{ticket['id']}/comments", headers=actor()).json()) == 1


def test_concurrent_duplicate_submission_creates_one_ticket(api, actor, seeded_url):
    body = payload()
    headers = actor()

    def send():
        return api.post("/api/v1/tickets", headers=headers, json=body)

    responses = parallel(send, send)
    assert sorted(r.status_code for r in responses) == [200, 201]
    assert responses[0].json()["id"] == responses[1].json()["id"]
    ticket = responses[0].json()
    assert len(history(api, actor, ticket)) == 1
    assert (
        scalar(
            seeded_url,
            "SELECT count(*) FROM knowops.audit_events WHERE resource_id=:id",
            id=uuid.UUID(ticket["id"]),
        )
        == 1
    )


def test_concurrent_starts_accept_only_one_version(api, actor):
    ticket = assigned(api, actor)
    headers = actor("li")

    def send():
        return api.post(
            f"/api/v1/tickets/{ticket['id']}/start",
            headers=headers,
            json={"expected_version": ticket["version"]},
        )

    responses = parallel(send, send)
    assert sorted(r.status_code for r in responses) == [200, 409]
    assert [e["event_type"] for e in history(api, actor, ticket)].count("start") == 1


def test_concurrent_close_and_reopen_have_one_winner(api, actor):
    ticket = resolved(api, actor)
    headers = actor()
    responses = parallel(
        lambda: api.post(
            f"/api/v1/tickets/{ticket['id']}/close",
            headers=headers,
            json={"expected_version": ticket["version"]},
        ),
        lambda: api.post(
            f"/api/v1/tickets/{ticket['id']}/reopen",
            headers=headers,
            json={
                "expected_version": ticket["version"],
                "reason": "VPN failed after another reconnect.",
            },
        ),
    )
    assert sorted(r.status_code for r in responses) == [200, 409]
    assert len(history(api, actor, ticket)) == 5


def test_failed_audit_rolls_back_ticket_events_and_allows_retry(
    api, actor, monkeypatch, seeded_url
):
    body = payload()
    original = service.record

    async def fail_after_history(*args, **kwargs):
        await original(*args, **kwargs)
        raise HTTPException(503, "Test-only audit failure")

    with monkeypatch.context() as patch:
        patch.setattr(service, "record", fail_after_history)
        assert api.post("/api/v1/tickets", headers=actor(), json=body).status_code == 503
    assert (
        api.get(
            f"/api/v1/tickets/submissions/{body['submission_key']}", headers=actor()
        ).status_code
        == 404
    )
    ticket = create(api, actor, body)
    assert len(history(api, actor, ticket)) == 1
    assert (
        scalar(
            seeded_url,
            "SELECT count(*) FROM knowops.audit_events WHERE resource_id=:id",
            id=uuid.UUID(ticket["id"]),
        )
        == 1
    )


def test_search_filters_and_pagination_keep_authorization(api, actor):
    ticket = create(api, actor, payload(title="Unique VPN " + uuid.uuid4().hex[:12]))
    response = api.get(
        "/api/v1/tickets",
        headers=actor(),
        params={"q": ticket["title"], "status": "pending", "category": "vpn", "limit": 1},
    )
    assert response.status_code == 200 and [t["id"] for t in response.json()] == [ticket["id"]]
    assert (
        api.get("/api/v1/tickets", headers=actor("chen"), params={"q": ticket["title"]}).json()
        == []
    )
    assert api.get("/api/v1/tickets", headers=actor(), params={"q": "%"}).json() == []
    assert api.get("/api/v1/tickets", headers=actor(), params={"limit": 101}).status_code == 422


def test_frontend_context_and_summary_are_scoped(api, actor):
    headers = actor()
    context = api.get("/api/v1/auth/context", headers=headers)
    assert context.json()["roles"] == ["employee"]
    assert context.json()["membership_id"] == str(demo.demo_id("member-wang"))
    before = api.get("/api/v1/tickets/summary?scope=mine", headers=headers).json()
    create(api, actor)
    after = api.get("/api/v1/tickets/summary?scope=mine", headers=headers).json()
    assert after["pending"] == before["pending"] + 1
    assert after["total"] == sum(after[s] for s in ("pending", "in_progress", "resolved", "closed"))
    assert api.get("/api/v1/tickets?scope=assigned", headers=headers).status_code == 403
    assert api.get("/api/v1/tickets/summary?scope=assigned", headers=headers).status_code == 403


def test_frontend_participants_do_not_disclose_other_members(api, actor):
    ticket = assigned(api, actor)
    path = f"/api/v1/tickets/{ticket['id']}/participants"
    people = api.get(path, headers=actor()).json()
    assert {row["display_name"] for row in people} == {"王同学", "李工", "赵管理员"}
    assert all(set(row) == {"membership_id", "display_name"} for row in people)
    assert api.get(path, headers=actor("chen")).status_code == 404
    assert api.get(path, headers=actor("zheng", "b")).status_code == 404
