import asyncio
import io
import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from test_auth_access import schema_url as schema_url  # noqa: F401
from test_auth_access import seeded_url as seeded_url  # noqa: F401
from test_auth_access import sql
from test_ticket_workflow import actor as actor  # noqa: F401
from test_ticket_workflow import parallel, scalar

from app.core.config import PROJECT_ROOT, Settings
from app.main import create_app
from app.schemas.agent import TicketFields
from app.services.answers import ModelFailure

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("KNOWOPS_RUN_DB_TESTS") != "1", reason="Requires local PostgreSQL"
    ),
]
FIELDS = {
    "title": "VPN access problem",
    "description": "Cannot connect to VPN since this morning after restarting the laptop.",
    "category": "vpn",
    "impact": "individual",
    "priority": "medium",
}


@pytest.fixture
def api(seeded_url):
    root = (PROJECT_ROOT / ".local-tmp").resolve()
    with TemporaryDirectory(prefix="agent-test-", dir=root) as temp:
        folder = Path(temp).resolve()
        assert folder.parent == root
        settings = Settings().model_copy(
            update={
                "database_name": seeded_url.database,
                "document_root": folder / "documents",
                "upload_root": folder / "uploads",
            }
        )
        with TestClient(create_app(settings)) as client:
            yield client


class Model:
    configured = True
    calls = 0

    async def generate(self, *args, **kwargs):
        self.calls += 1
        return TicketFields(**FIELDS)


def chat(api, actor):
    api.app.state.answer_generator = Model()
    cid = str(uuid.uuid4())
    assert (
        api.post("/api/v1/agent/conversations", headers=actor(), json={"id": cid}).status_code
        == 200
    )
    return cid


def send(api, actor, cid, **changes):
    body = {
        "request_id": str(uuid.uuid4()),
        "expected_version": 1,
        "content": "VPN 无法连接，请帮忙报修。",
        "mode": "ticket",
        **changes,
    }
    response = api.post(f"/api/v1/agent/conversations/{cid}/messages", headers=actor(), json=body)
    return response, body


def detail(api, actor, cid):
    return api.get("/api/v1/agent/conversations/" + cid, headers=actor()).json()


def test_collect_confirm_replay_and_restore(api, actor, seeded_url):
    cid = chat(api, actor)
    invalid, _ = send(api, actor, cid, mode="answer", content="x" * 301)
    assert invalid.status_code == 422 and not detail(api, actor, cid)["messages"]
    outcome, body = send(api, actor, cid)
    assert outcome.status_code == 200, outcome.text
    assert outcome.json()["status"] == "waiting_confirmation"
    data = detail(api, actor, cid)
    assert len(data["messages"]) == 2 and len(data["drafts"]) == 1
    stale, _ = send(api, actor, cid)
    assert stale.status_code == 409 and len(detail(api, actor, cid)["messages"]) == 2
    draft = data["drafts"][0]
    replay, _ = send(api, actor, cid, **body)
    assert replay.status_code == 200 and api.app.state.answer_generator.calls == 1
    path = "/api/v1/agent/drafts/" + draft["id"] + "/confirm"
    payload = {"revision_id": draft["revision"]["id"]}
    first = api.post(path, headers=actor(), json=payload)
    assert first.status_code == 200, first.text
    again = api.post(path, headers=actor(), json=payload)
    assert again.json() == first.json()
    assert detail(api, actor, cid)["drafts"][0]["status"] == "submitted"
    assert (
        scalar(
            seeded_url,
            "SELECT source FROM knowops.tickets WHERE id=:id",
            id=uuid.UUID(first.json()["ticket_id"]),
        )
        == "agent"
    )


def test_modified_draft_invalidates_confirmation_and_concurrent_confirm(api, actor, seeded_url):
    cid = chat(api, actor)
    response, _ = send(api, actor, cid)
    assert response.status_code == 200
    draft = detail(api, actor, cid)["drafts"][0]
    old = draft["revision"]["id"]
    changed = api.patch(
        "/api/v1/agent/drafts/" + draft["id"],
        headers=actor(),
        json={
            **FIELDS,
            "title": "VPN access still broken",
            "expected_revision_id": old,
            "attachment_ids": [],
        },
    )
    assert changed.status_code == 200, changed.text
    path = "/api/v1/agent/drafts/" + draft["id"] + "/confirm"
    assert api.post(path, headers=actor(), json={"revision_id": old}).status_code == 409
    new = changed.json()["revision"]["id"]
    results = parallel(
        lambda: api.post(path, headers=actor(), json={"revision_id": new}),
        lambda: api.post(path, headers=actor(), json={"revision_id": new}),
    )
    assert [r.status_code for r in results] == [200, 200]
    assert results[0].json() == results[1].json()


def test_private_conversations_and_drafts_even_for_admin(api, actor):
    cid = chat(api, actor)
    send(api, actor, cid)
    draft = detail(api, actor, cid)["drafts"][0]
    for user, org in [("chen", "a"), ("zhao", "a"), ("zheng", "b")]:
        headers = actor(user, org)
        assert api.get("/api/v1/agent/conversations/" + cid, headers=headers).status_code == 404
        assert (
            api.post(
                "/api/v1/agent/drafts/" + draft["id"] + "/confirm",
                headers=headers,
                json={"revision_id": draft["revision"]["id"]},
            ).status_code
            == 404
        )


def test_missing_fields_follow_up_and_cancel(api, actor):
    cid = chat(api, actor)

    class Incomplete(Model):
        async def generate(self, *args, **kwargs):
            return TicketFields(title="VPN issue")

    api.app.state.answer_generator = Incomplete()
    result, _ = send(api, actor, cid)
    assert result.json()["status"] == "waiting_input"
    data = detail(api, actor, cid)
    assert "影响范围" in data["messages"][-1]["content"]
    draft = data["drafts"][0]
    assert (
        api.post(
            "/api/v1/agent/drafts/" + draft["id"] + "/confirm",
            headers=actor(),
            json={"revision_id": draft["revision"]["id"]},
        ).status_code
        == 409
    )
    copied = api.post(
        "/api/v1/agent/drafts/" + draft["id"] + "/copy",
        headers=actor(),
        json={"id": str(uuid.uuid4())},
    )
    assert copied.status_code == 200, copied.text
    replacement = detail(api, actor, copied.json()["conversation_id"])["drafts"][0]
    assert replacement["status"] == "collecting"
    assert replacement["revision"]["number"] == 1 and not replacement["revision"]["attachment_ids"]
    api.app.state.answer_generator = Model()
    follow, _ = send(
        api,
        actor,
        cid,
        expected_version=data["version"],
        content="只影响我个人，今天上午开始无法连接，重启电脑无效。",
    )
    assert follow.json()["status"] == "waiting_confirmation"
    new = detail(api, actor, cid)["drafts"][0]
    assert new["id"] == draft["id"] and new["revision"]["number"] == 2
    path = "/api/v1/agent/drafts/" + new["id"]
    assert (
        api.post(
            path + "/cancel", headers=actor(), json={"revision_id": new["revision"]["id"]}
        ).status_code
        == 200
    )
    assert (
        api.post(
            path + "/confirm", headers=actor(), json={"revision_id": new["revision"]["id"]}
        ).status_code
        == 409
    )


def test_model_failure_retry_and_lease_recovery(api, actor, seeded_url):
    cid = chat(api, actor)

    class Broken(Model):
        async def generate(self, *args, **kwargs):
            raise ModelFailure("model_timeout")

    api.app.state.answer_generator = Broken()
    failed, body = send(api, actor, cid)
    assert failed.json()["status"] == "failed"
    assert len(detail(api, actor, cid)["messages"]) == 1
    sql(
        seeded_url,
        "UPDATE knowops.agent_runs SET status='running', lease_token=:token, "
        "lease_expires_at=:expires WHERE id=:id",
        token=uuid.uuid4(),
        expires=datetime.now(UTC) - timedelta(seconds=1),
        id=uuid.UUID(body["request_id"]),
    )
    api.app.state.answer_generator = Model()
    recovered = api.post("/api/v1/agent/runs/" + body["request_id"] + "/resume", headers=actor())
    assert recovered.status_code == 200, recovered.text
    assert recovered.json()["status"] == "waiting_confirmation"
    assert len(detail(api, actor, cid)["messages"]) == 2


def test_expired_confirmation_rejected(api, actor, seeded_url):
    cid = chat(api, actor)
    send(api, actor, cid)
    draft = detail(api, actor, cid)["drafts"][0]
    # Append a historical revision (snapshots are immutable) satisfying the 24h constraint.
    new = uuid.uuid4()
    sql(
        seeded_url,
        "INSERT INTO knowops.draft_revisions "
        "(id,organization_id,draft_id,revision_number,title,description,category,impact,"
        "priority,created_at,expires_at) "
        "SELECT :new,organization_id,draft_id,2,title,description,category,impact,priority, "
        "now()-interval '25 hours',now()-interval '1 hour' "
        "FROM knowops.draft_revisions WHERE id=:old",
        new=new,
        old=uuid.UUID(draft["revision"]["id"]),
    )
    sql(
        seeded_url,
        "UPDATE knowops.ticket_drafts SET current_revision_id=:rev WHERE id=:id",
        rev=new,
        id=uuid.UUID(draft["id"]),
    )
    assert detail(api, actor, cid)["drafts"][0]["status"] == "expired"
    copied = api.post(
        "/api/v1/agent/drafts/" + draft["id"] + "/copy",
        headers=actor(),
        json={"id": str(uuid.uuid4())},
    )
    assert copied.status_code == 200, copied.text
    assert (
        detail(api, actor, copied.json()["conversation_id"])["drafts"][0]["status"]
        == "pending_confirmation"
    )
    assert (
        api.post(
            "/api/v1/agent/drafts/" + draft["id"] + "/confirm",
            headers=actor(),
            json={"revision_id": str(new)},
        ).status_code
        == 409
    )


def test_draft_attachment_manifest_is_confirmed_and_claimed(api, actor, seeded_url):
    cid = chat(api, actor)
    send(api, actor, cid)
    draft = detail(api, actor, cid)["drafts"][0]
    image = io.BytesIO()
    Image.new("RGB", (2, 2), "blue").save(image, format="PNG")
    uploaded = api.post(
        "/api/v1/uploads?filename=agent-test.png",
        headers={**actor(), "Content-Type": "image/png"},
        content=image.getvalue(),
    )
    assert uploaded.status_code == 201, uploaded.text
    edit = api.patch(
        "/api/v1/agent/drafts/" + draft["id"],
        headers=actor(),
        json={
            **FIELDS,
            "expected_revision_id": draft["revision"]["id"],
            "attachment_ids": [uploaded.json()["id"]],
        },
    )
    assert edit.status_code == 200, edit.text
    assert edit.json()["revision"]["attachments"][0]["filename"] == "agent-test.png"
    result = api.post(
        "/api/v1/agent/drafts/" + draft["id"] + "/confirm",
        headers=actor(),
        json={"revision_id": edit.json()["revision"]["id"]},
    )
    assert result.status_code == 200, result.text
    assert (
        scalar(
            seeded_url,
            "SELECT count(*) FROM knowops.ticket_attachments WHERE ticket_id=:id",
            id=uuid.UUID(result.json()["ticket_id"]),
        )
        == 1
    )


def test_old_execution_lease_cannot_publish_after_takeover(api, actor, seeded_url):
    cid = chat(api, actor)
    rid = uuid.uuid4()

    class TakenOver(Model):
        async def generate(self, *args, **kwargs):
            await asyncio.to_thread(
                sql,
                seeded_url,
                "UPDATE knowops.agent_runs SET lease_token=:token, "
                "lease_expires_at=now()-interval '1 second' WHERE id=:id",
                token=uuid.uuid4(),
                id=rid,
            )
            return TicketFields(**FIELDS)

    api.app.state.answer_generator = TakenOver()
    result, _ = send(api, actor, cid, request_id=str(rid))
    assert result.status_code == 409
    assert not detail(api, actor, cid)["drafts"]
    api.app.state.answer_generator = Model()
    resume = api.post("/api/v1/agent/runs/" + str(rid) + "/resume", headers=actor())
    assert resume.json()["status"] == "waiting_confirmation"
    assert len(detail(api, actor, cid)["messages"]) == 2


def test_saved_answer_citation_rechecks_live_access(api, actor):
    from test_knowledge_retrieval import TestEmbedder, process
    from test_knowledge_uploads import base, upload

    from app.services.answers import GeneratedAnswer

    cid = chat(api, actor)
    kb = base(api, actor, ["employee"])
    upload(api, actor, kb)
    process(api)
    api.app.state.embedder = TestEmbedder()

    class Answer(Model):
        async def generate(self, *args, **kwargs):
            return GeneratedAnswer.model_validate(
                {
                    "sufficient": True,
                    "claims": [
                        {
                            "text": "请联系 IT 申请权限。",
                            "evidence": [{"source_id": 1, "quote": "Request access from IT."}],
                        }
                    ],
                }
            )

    api.app.state.answer_generator = Answer()
    result, _ = send(
        api, actor, cid, mode="answer", knowledge_base_id=kb["id"], content="如何申请权限？"
    )
    assert result.json()["status"] == "succeeded"
    message = detail(api, actor, cid)["messages"][-1]
    assert "[1]" in message["content"]
    path = "/api/v1/agent/messages/" + message["id"] + "/citations"
    assert api.get(path, headers=actor()).json()[0]["source_number"] == 1
    api.patch(
        "/api/v1/knowledge-bases/" + kb["id"],
        headers=actor("zhao"),
        json={"expected_version": kb["version"], "name": kb["name"], "granted_roles": []},
    )
    assert api.get(path, headers=actor()).json() == []
    assert detail(api, actor, cid)["messages"][-1]["content"] == message["content"]


def test_retrieval_revoked_during_generation_records_failure_without_private_reply(
    api, actor, seeded_url
):
    from test_knowledge_retrieval import TestEmbedder, process
    from test_knowledge_uploads import base, upload

    from app.services.answers import GeneratedAnswer

    cid = chat(api, actor)
    kb = base(api, actor, ["employee"])
    upload(api, actor, kb)
    process(api)
    api.app.state.embedder = TestEmbedder()

    class Revoked(Model):
        async def generate(self, *args, **kwargs):
            await asyncio.to_thread(
                sql,
                seeded_url,
                "DELETE FROM knowops.knowledge_base_role_grants WHERE knowledge_base_id=:id",
                id=uuid.UUID(kb["id"]),
            )
            return GeneratedAnswer.model_validate(
                {
                    "sufficient": True,
                    "claims": [
                        {
                            "text": "私有资料不得泄露",
                            "evidence": [{"source_id": 1, "quote": "Request access from IT."}],
                        }
                    ],
                }
            )

    api.app.state.answer_generator = Revoked()
    response, _ = send(
        api, actor, cid, mode="answer", knowledge_base_id=kb["id"], content="如何申请权限？"
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "failed"
    assert len(detail(api, actor, cid)["messages"]) == 1
