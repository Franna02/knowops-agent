"""Real PostgreSQL queue/search policy tests; deterministic inference double only here."""

import asyncio
import io
import os
import uuid

import pytest
from pypdf import PdfWriter
from test_auth_access import schema_url as schema_url  # noqa: F401
from test_auth_access import seeded_url as seeded_url  # noqa: F401
from test_auth_access import sql
from test_knowledge_uploads import api as api  # noqa: F401
from test_knowledge_uploads import base, upload
from test_ticket_workflow import actor as actor  # noqa: F401
from test_ticket_workflow import scalar

from app.db.session import Database
from app.services.indexing import claim, finish, prepare, process_one

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("KNOWOPS_RUN_DB_TESTS") != "1", reason="Requires local PostgreSQL"
    ),
]


class TestEmbedder:
    __test__ = False

    def encode(self, texts, *, query=False):
        return [[1.0] + [0.0] * 511 for _ in texts]


def run(api, fn):
    async def work():
        database = Database(api.app.state.settings)
        try:
            return await fn(database)
        finally:
            await database.close()

    return asyncio.run(work())


def process(api):
    return run(api, lambda db: process_one(db, api.app.state.settings, TestEmbedder()))


def search(api, actor, kb, name="wang", org="a"):
    api.app.state.embedder = TestEmbedder()
    return api.post(
        "/api/v1/knowledge/search",
        headers=actor(name, org),
        json={"query": "VPN password", "knowledge_base_id": kb["id"], "min_score": 0.3},
    )


def test_publish_citations_scope_and_removed_filter(api, actor, seeded_url):
    kb = base(api, actor, ["employee"])
    outcome = upload(api, actor, kb).json()
    assert search(api, actor, kb).json()["hits"] == []
    assert process(api)
    hits = search(api, actor, kb).json()["hits"]
    assert len(hits) == 1
    assert hits[0]["version_id"] == outcome["uploaded_version"]["id"]
    assert hits[0]["section_title"] == "VPN guide"
    assert "Request access" in hits[0]["content"]
    assert search(api, actor, kb, "zheng", "b").status_code == 404
    detail = api.get(f"/api/v1/documents/{outcome['document']['id']}", headers=actor("zhao")).json()
    assert detail["latest_version"]["chunk_count"] == 1
    assert (
        api.post(
            f"/api/v1/documents/{detail['id']}/remove",
            headers=actor("zhao"),
            json={"expected_version": detail["version"]},
        ).status_code
        == 200
    )
    assert search(api, actor, kb).json()["hits"] == []


def test_failed_new_version_keeps_old_and_retry_is_admin_only(api, actor, seeded_url):
    kb = base(api, actor, ["employee"])
    first = upload(api, actor, kb).json()
    assert process(api)
    doc = api.get(f"/api/v1/documents/{first['document']['id']}", headers=actor("zhao")).json()
    stream = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.write(stream)
    new = upload(api, actor, kb, filename="scan.pdf", data=stream.getvalue(), document=doc).json()
    assert process(api)
    hits = search(api, actor, kb).json()["hits"]
    assert hits[0]["version_id"] == first["uploaded_version"]["id"]
    path = f"/api/v1/documents/{doc['id']}/versions/{new['uploaded_version']['id']}/retry"
    assert api.post(path, headers=actor()).status_code == 403
    assert api.post(path, headers=actor("zhao")).json()["status"] == "queued"
    assert api.post(path, headers=actor("zhao")).status_code == 409
    # Drain scan retry to avoid leaking queued jobs between tests.
    assert process(api)


def test_revoked_role_and_incompatible_embedding_never_leak(api, actor, seeded_url):
    kb = base(api, actor, ["employee"])
    upload(api, actor, kb)
    assert process(api)
    assert search(api, actor, kb).json()["hits"]
    assert (
        api.patch(
            f"/api/v1/knowledge-bases/{kb['id']}",
            headers=actor("zhao"),
            json={"expected_version": kb["version"], "name": kb["name"], "granted_roles": []},
        ).status_code
        == 200
    )
    assert search(api, actor, kb).status_code == 404
    sql(
        seeded_url,
        "UPDATE knowops.document_chunks SET embedding_model='different', "
        "embedding_dimensions=3, embedding='[1,0,0]' WHERE document_version_id IN "
        "(SELECT v.id FROM knowops.document_versions v JOIN knowops.documents d "
        "ON v.document_id=d.id WHERE d.knowledge_base_id=:id)",
        id=uuid.UUID(kb["id"]),
    )
    assert search(api, actor, kb, "zhao").json()["hits"] == []


def test_late_worker_cannot_restore_removed_document(api, actor, seeded_url):
    kb = base(api, actor)
    outcome = upload(api, actor, kb).json()
    job = run(api, claim)
    chunks, vectors = prepare(job, api.app.state.settings.document_root, TestEmbedder())
    doc = outcome["document"]
    assert (
        api.post(
            f"/api/v1/documents/{doc['id']}/remove",
            headers=actor("zhao"),
            json={"expected_version": doc["version"]},
        ).status_code
        == 200
    )
    run(api, lambda db: finish(db, job, chunks, vectors))
    assert (
        scalar(
            seeded_url,
            "SELECT current_version_id FROM knowops.documents WHERE id=:id",
            id=uuid.UUID(doc["id"]),
        )
        is None
    )


def test_lease_recovery_fences_old_worker(api, actor, seeded_url):
    kb = base(api, actor)
    upload(api, actor, kb)
    old = run(api, claim)
    assert run(api, claim) is None
    sql(
        seeded_url,
        "UPDATE knowops.document_versions SET lease_expires_at=now()-interval '1 second' "
        "WHERE id=:id",
        id=old.id,
    )
    recovered = run(api, claim)
    assert recovered.id == old.id and recovered.lease_token != old.lease_token
    assert not run(api, lambda db: finish(db, old, error="PROCESSING_FAILED"))
    chunks, vectors = prepare(recovered, api.app.state.settings.document_root, TestEmbedder())
    assert run(api, lambda db: finish(db, recovered, chunks, vectors))


def test_out_of_order_completion_never_downgrades_current_version(api, actor, seeded_url):
    kb = base(api, actor, ["employee"])
    first = upload(api, actor, kb).json()
    old = run(api, claim)
    newest = upload(
        api, actor, kb, data=b"# New VPN\nNew password instructions.", document=first["document"]
    ).json()
    new = run(api, claim)
    chunks, vectors = prepare(new, api.app.state.settings.document_root, TestEmbedder())
    run(api, lambda db: finish(db, new, chunks, vectors))
    chunks, vectors = prepare(old, api.app.state.settings.document_root, TestEmbedder())
    run(api, lambda db: finish(db, old, chunks, vectors))
    assert (
        search(api, actor, kb).json()["hits"][0]["version_id"] == newest["uploaded_version"]["id"]
    )


def test_model_failure_and_search_input_validation(api, actor):
    kb = base(api, actor, ["employee"])

    class Broken:
        def encode(self, *args, **kwargs):
            raise RuntimeError("private diagnostic must never appear")

    api.app.state.embedder = Broken()
    response = api.post(
        "/api/v1/knowledge/search",
        headers=actor(),
        json={"query": "VPN", "knowledge_base_id": kb["id"]},
    )
    assert response.status_code == 503 and "private diagnostic" not in response.text
    for fields in (
        {"query": " "},
        {"query": "x", "top_k": 21},
        {"query": "x", "min_score": 2},
        {"query": "x" * 301},
    ):
        assert api.post("/api/v1/knowledge/search", headers=actor(), json=fields).status_code == 422


def test_global_search_excludes_private_bases(api, actor):
    public = base(api, actor, ["employee"])
    private = base(api, actor)
    accessible = upload(api, actor, public).json()
    hidden = upload(api, actor, private).json()
    assert process(api) and process(api)
    api.app.state.embedder = TestEmbedder()
    response = api.post(
        "/api/v1/knowledge/search", headers=actor(), json={"query": "VPN", "top_k": 20}
    )
    assert response.status_code == 200
    document_ids = {hit["document_id"] for hit in response.json()["hits"]}
    assert accessible["document"]["id"] in document_ids
    assert hidden["document"]["id"] not in document_ids
