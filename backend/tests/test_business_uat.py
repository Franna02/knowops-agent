"""24 specification scenarios, reset and reseeded independently in a disposable database.

Model outputs are explicit doubles here; real model/UI evidence is recorded separately.
"""

import inspect
import io
import os
import re

import pytest
import test_agent_workflow as agent
import test_auth_access as auth
import test_files_members as files
import test_knowledge_answers as answers
import test_knowledge_retrieval as retrieval
import test_knowledge_uploads as knowledge
import test_ticket_workflow as tickets
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from test_auth_access import schema_url as schema_url  # noqa: F401
from test_ticket_workflow import actor as actor  # noqa: F401

from app.db.base import Base
from app.services.indexing import process_one

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.getenv("KNOWOPS_RUN_DB_TESTS") != "1", reason="Requires PostgreSQL"),
]


@pytest.fixture
def seeded_url(schema_url):
    assert re.fullmatch(r"knowops_test_[0-9a-f]{12}", schema_url.database)
    tables = ",".join("knowops." + t.name for t in Base.metadata.tables.values())
    auth.sql(schema_url, "TRUNCATE " + tables + " CASCADE")
    return auth.seeded_url.__wrapped__(schema_url)


@pytest.fixture
def api(seeded_url):
    yield from agent.api.__wrapped__(seeded_url)


def pdf_bytes():
    writer = PdfWriter()
    page = writer.add_blank_page(width=600, height=800)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
    )
    stream = DecodedStreamObject()
    stream.set_data(
        b"BT /F1 12 Tf 30 740 Td "
        b"(VPN activation: contact the IT help desk to request access.) Tj ET"
    )
    page[NameObject("/Contents")] = writer._add_object(stream)
    data = io.BytesIO()
    writer.write(data)
    return data.getvalue()


GROUPS = {
    "UAT03": [
        retrieval.test_failed_new_version_keeps_old_and_retry_is_admin_only,
        retrieval.test_lease_recovery_fences_old_worker,
    ],
    "UAT05": [
        answers.test_answer_sources_and_cross_org_no_model_call,
        agent.test_saved_answer_citation_rechecks_live_access,
    ],
    "UAT06": [
        answers.test_no_hits_skips_generation,
        agent.test_missing_fields_follow_up_and_cancel,
    ],
    "UAT08": [agent.test_modified_draft_invalidates_confirmation_and_concurrent_confirm],
    "UAT09": [
        agent.test_expired_confirmation_rejected,
        agent.test_missing_fields_follow_up_and_cancel,
    ],
    "UAT10": [
        knowledge.test_staff_cannot_manage_and_other_org_cannot_see_kb,
        retrieval.test_global_search_excludes_private_bases,
    ],
    "UAT11": [
        retrieval.test_revoked_role_and_incompatible_embedding_never_leak,
        retrieval.test_late_worker_cannot_restore_removed_document,
    ],
    "UAT12": [
        files.test_real_image_upload_and_authorized_download,
        tickets.test_cross_org_and_other_owner_cannot_read_or_mutate,
    ],
    "UAT13": [tickets.test_start_requires_assignee_and_assignment_preserves_pending],
    "UAT14": [
        tickets.test_reply_resolve_and_only_submitter_can_close,
        tickets.test_closed_ticket_rejects_all_commands_without_success_history,
    ],
    "UAT15": [tickets.test_reopen_and_reassign_remove_previous_handler_access],
    "UAT16": [
        tickets.test_stale_version_never_writes_reply_or_event,
        tickets.test_concurrent_close_and_reopen_have_one_winner,
    ],
    "UAT19": [
        agent.test_modified_draft_invalidates_confirmation_and_concurrent_confirm,
        tickets.test_concurrent_duplicate_submission_creates_one_ticket,
    ],
    "UAT22": [
        files.test_attachment_claim_limit_ownership_replay_and_reuse,
        agent.test_draft_attachment_manifest_is_confirmed_and_claimed,
    ],
    "UAT23": [
        agent.test_model_failure_retry_and_lease_recovery,
        agent.test_retrieval_revoked_during_generation_records_failure_without_private_reply,
    ],
}


@pytest.mark.parametrize("case", [f"UAT{i:02}" for i in range(1, 25)])
def test_specification_case(case, api, actor, seeded_url, monkeypatch):
    if case in GROUPS:
        for function in GROUPS[case]:
            values = {
                "api": api,
                "actor": actor,
                "seeded_url": seeded_url,
                "monkeypatch": monkeypatch,
            }
            function(**{k: values[k] for k in inspect.signature(function).parameters})
        return
    if case == "UAT01":
        kb = knowledge.base(api, actor, ["employee"])
        result = knowledge.upload(api, actor, kb, filename="vpn.pdf", data=pdf_bytes()).json()
        assert retrieval.process(api)
        hits = retrieval.search(api, actor, kb).json()["hits"]
        assert hits[0]["page_number"] == 1 and "IT help desk" in hits[0]["content"]
        assert (
            api.get(
                f"/api/v1/documents/{result['document']['id']}/versions/{result['uploaded_version']['id']}/content",
                headers=actor(),
            ).content
            == pdf_bytes()
        )
    elif case == "UAT02":
        kb = knowledge.base(api, actor)
        for filename, data, code in [
            ("big.pdf", b"x" * (21 * 1024 * 1024), 413),
            ("fake.pdf", b"not PDF", 422),
            ("broken.docx", b"PKbroken", 422),
        ]:
            assert (
                knowledge.upload(api, actor, kb, filename=filename, data=data).status_code == code
            )
    elif case == "UAT04":
        kb = knowledge.base(api, actor, ["employee"])
        old = knowledge.upload(api, actor, kb).json()
        retrieval.process(api)
        doc = api.get("/api/v1/documents/" + old["document"]["id"], headers=actor("zhao")).json()
        new = knowledge.upload(
            api, actor, kb, document=doc, data=b"# VPN\nNew access: call IT help desk."
        ).json()

        class Broken:
            def encode(self, *args, **kwargs):
                raise RuntimeError("temporary inference failure")

        retrieval.run(api, lambda db: process_one(db, api.app.state.settings, Broken()))
        assert (
            retrieval.search(api, actor, kb).json()["hits"][0]["version_id"]
            == old["uploaded_version"]["id"]
        )
        retry = api.post(
            f"/api/v1/documents/{doc['id']}/versions/{new['uploaded_version']['id']}/retry",
            headers=actor("zhao"),
        )
        assert retry.status_code == 200
        assert retrieval.process(api)
        assert (
            retrieval.search(api, actor, kb).json()["hits"][0]["version_id"]
            == new["uploaded_version"]["id"]
        )
    elif case == "UAT07":
        cid = agent.chat(api, actor)
        agent.send(api, actor, cid)
        draft = agent.detail(api, actor, cid)["drafts"][0]
        edit = api.patch(
            "/api/v1/agent/drafts/" + draft["id"],
            headers=actor(),
            json={
                **agent.FIELDS,
                "title": "1234",
                "description": "x" * 19,
                "category": None,
                "expected_revision_id": draft["revision"]["id"],
            },
        )
        assert edit.json()["status"] == "collecting"
        assert (
            api.post(
                "/api/v1/agent/drafts/" + draft["id"] + "/confirm",
                headers=actor(),
                json={"revision_id": edit.json()["revision"]["id"]},
            ).status_code
            == 409
        )
        fixed = api.patch(
            "/api/v1/agent/drafts/" + draft["id"],
            headers=actor(),
            json={
                **agent.FIELDS,
                "title": "12345",
                "description": "x" * 20,
                "expected_revision_id": edit.json()["revision"]["id"],
            },
        )
        assert fixed.json()["status"] == "pending_confirmation"
    elif case == "UAT17":
        agent.test_private_conversations_and_drafts_even_for_admin(api, actor)
        summary = api.get("/api/v1/agent/runs", headers=actor("zhao"))
        assert summary.status_code == 200 and summary.json()
        assert all(
            set(r) == {"id", "status", "attempt", "error_code", "mode", "created_at"}
            for r in summary.json()
        )
        assert api.get("/api/v1/agent/runs", headers=actor()).status_code == 403
        assert api.get("/api/v1/agent/runs", headers=actor("zheng", "b")).json() == []
    elif case == "UAT18":
        files.test_last_admin_and_open_handler_guards(api, actor)
        assert (
            tickets.scalar(
                seeded_url,
                "SELECT count(*) FROM knowops.audit_events WHERE action='member.change_rejected'",
            )
            == 4
        )
        files.test_member_management_role_version_and_immediate_session_revoke(api, actor)
    elif case == "UAT20":
        cid = agent.chat(api, actor)
        agent.send(api, actor, cid)
        draft = agent.detail(api, actor, cid)["drafts"][0]
        payload = {"revision_id": draft["revision"]["id"]}
        api.post(
            "/api/v1/agent/drafts/" + draft["id"] + "/confirm", headers=actor(), json=payload
        )  # discard response
        found = api.get(
            "/api/v1/agent/drafts/" + draft["id"] + "/submission", headers=actor()
        ).json()
        assert found["status"] == "submitted"
        replay = api.post(
            "/api/v1/agent/drafts/" + draft["id"] + "/confirm", headers=actor(), json=payload
        )
        assert replay.json()["ticket_id"] == found["ticket_id"]
        runs = api.get("/api/v1/agent/runs", headers=actor("zhao")).json()
        assert all(r["status"] == "succeeded" for r in runs)
    elif case == "UAT21":
        cid = agent.chat(api, actor)
        agent.send(api, actor, cid)
        before = agent.detail(api, actor, cid)["drafts"][0]
        with TestClient(
            __import__("app.main", fromlist=["create_app"]).create_app(api.app.state.settings)
        ) as restarted:
            state = restarted.get("/api/v1/agent/conversations/" + cid, headers=actor()).json()
            assert state["drafts"][0]["revision"]["id"] == before["revision"]["id"]
            assert (
                state["drafts"][0]["status"] == "pending_confirmation"
                and not state["drafts"][0]["ticket_id"]
            )
            path = "/api/v1/agent/drafts/" + before["id"] + "/confirm"
            body = {"revision_id": before["revision"]["id"]}
            both = tickets.parallel(
                lambda: restarted.post(path, headers=actor(), json=body),
                lambda: api.post(path, headers=actor(), json=body),
            )
            assert both[0].json() == both[1].json() and both[0].status_code == 200
    elif case == "UAT24":
        cid = agent.chat(api, actor)
        agent.send(api, actor, cid)
        draft = agent.detail(api, actor, cid)["drafts"][0]
        created = api.post(
            "/api/v1/agent/drafts/" + draft["id"] + "/confirm",
            headers=actor(),
            json={"revision_id": draft["revision"]["id"]},
        ).json()
        ticket = api.get("/api/v1/tickets/" + created["ticket_id"], headers=actor()).json()
        for action, who, extra in [
            ("assign", "zhao", {"assigned_to_membership_id": str(auth.demo.demo_id("member-li"))}),
            ("start", "li", {}),
            (
                "resolve",
                "li",
                {"resolution": "VPN authorization restored for the fictional UAT case."},
            ),
            ("close", "wang", {}),
        ]:
            response = tickets.command(api, actor, ticket, action, who, **extra)
            assert response.status_code == 200, response.text
            ticket = response.json()
        assert ticket["status"] == "closed" and len(tickets.history(api, actor, ticket)) == 5
    else:
        raise AssertionError("Unimplemented specification scenario " + case)
