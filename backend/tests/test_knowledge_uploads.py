import io
import os
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from test_auth_access import schema_url as schema_url  # noqa: F401
from test_auth_access import seeded_url as seeded_url  # noqa: F401
from test_auth_access import sql
from test_ticket_workflow import actor as actor  # noqa: F401
from test_ticket_workflow import parallel, scalar

from app.core.config import PROJECT_ROOT, Settings
from app.main import create_app
from app.services import knowledge as service

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("KNOWOPS_RUN_DB_TESTS") != "1", reason="Requires local PostgreSQL"
    ),
]


@pytest.fixture
def api(seeded_url):
    base = (PROJECT_ROOT / ".local-tmp").resolve()
    with TemporaryDirectory(prefix="knowledge-test-", dir=base) as name:
        directory = Path(name).resolve()
        assert directory.parent == base
        settings = Settings().model_copy(
            update={"database_name": seeded_url.database, "document_root": directory / "documents"}
        )
        with TestClient(create_app(settings)) as client:
            yield client


def base(api, actor, roles=None):
    response = api.post(
        "/api/v1/knowledge-bases",
        headers=actor("zhao"),
        json={
            "submission_key": str(uuid.uuid4()),
            "name": "KB test " + uuid.uuid4().hex[:6],
            "granted_roles": roles or [],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def upload(
    api,
    actor,
    kb,
    *,
    filename="guide.md",
    data=b"# VPN guide\nRequest access from IT.",
    key=None,
    document=None,
    expected=None,
):
    path = (
        f"/api/v1/documents/{document['id']}/versions"
        if document
        else f"/api/v1/knowledge-bases/{kb['id']}/documents"
    )
    params = {"filename": filename, "upload_key": key or str(uuid.uuid4())}
    if document:
        params["expected_version"] = expected or document["version"]
    return api.post(
        path,
        headers={**actor("zhao"), "Content-Type": "application/octet-stream"},
        params=params,
        content=data,
    )


def ready(url, outcome):
    sql(
        url,
        "UPDATE knowops.document_versions SET status='ready' WHERE id=:id",
        id=uuid.UUID(outcome["uploaded_version"]["id"]),
    )
    sql(
        url,
        "UPDATE knowops.documents SET current_version_id=:version WHERE id=:id",
        version=uuid.UUID(outcome["uploaded_version"]["id"]),
        id=uuid.UUID(outcome["document"]["id"]),
    )


def test_knowledge_base_default_private_create_replay_and_role_update(api, actor):
    body = {"submission_key": str(uuid.uuid4()), "name": " Admin-only KB "}
    first = api.post("/api/v1/knowledge-bases", headers=actor("zhao"), json=body)
    assert first.status_code == 201
    kb = first.json()
    assert kb["name"] == "Admin-only KB" and kb["granted_roles"] == []
    replay = api.post("/api/v1/knowledge-bases", headers=actor("zhao"), json=body)
    assert replay.status_code == 200 and replay.json()["id"] == kb["id"]
    assert api.get(f"/api/v1/knowledge-bases/{kb['id']}", headers=actor()).status_code == 404
    changed = api.patch(
        f"/api/v1/knowledge-bases/{kb['id']}",
        headers=actor("zhao"),
        json={"expected_version": 1, "name": kb["name"], "granted_roles": ["employee"]},
    )
    assert changed.status_code == 200 and changed.json()["version"] == 2
    assert api.get(f"/api/v1/knowledge-bases/{kb['id']}", headers=actor()).status_code == 200
    assert (
        api.patch(
            f"/api/v1/knowledge-bases/{kb['id']}",
            headers=actor("zhao"),
            json={"expected_version": 1, "name": "Stale", "granted_roles": []},
        ).status_code
        == 409
    )
    assert (
        api.post(
            "/api/v1/knowledge-bases", headers=actor("zhao"), json={**body, "name": "Changed"}
        ).status_code
        == 409
    )


def test_staff_cannot_manage_and_other_org_cannot_see_kb(api, actor):
    kb = base(api, actor, ["employee", "handler"])
    assert (
        api.post(
            "/api/v1/knowledge-bases",
            headers=actor(),
            json={"submission_key": str(uuid.uuid4()), "name": "forbidden"},
        ).status_code
        == 403
    )
    for name, org in (("wang", "a"), ("li", "a"), ("zheng", "b")):
        headers = actor(name, org)
        assert api.patch(
            f"/api/v1/knowledge-bases/{kb['id']}",
            headers=headers,
            json={"expected_version": 1, "name": "forged", "granted_roles": []},
        ).status_code == (404 if org == "b" else 403)
    assert (
        api.get(f"/api/v1/knowledge-bases/{kb['id']}", headers=actor("zheng", "b")).status_code
        == 404
    )


def test_upload_queued_private_source_and_no_fake_index(api, actor, seeded_url):
    kb = base(api, actor, ["employee"])
    response = upload(api, actor, kb)
    assert response.status_code == 201, response.text
    result = response.json()
    doc, version = result["document"], result["uploaded_version"]
    assert version["status"] == "queued" and doc["current_version_id"] is None
    assert "storage_key" not in str(result) and "sha256" not in str(result)
    assert (
        scalar(
            seeded_url,
            "SELECT count(*) FROM knowops.document_chunks WHERE document_version_id=:id",
            id=uuid.UUID(version["id"]),
        )
        == 0
    )
    path = f"/api/v1/documents/{doc['id']}/versions/{version['id']}/content"
    downloaded = api.get(path, headers=actor("zhao"))
    assert downloaded.status_code == 200 and downloaded.content.startswith(b"# VPN")
    assert downloaded.headers["x-content-type-options"] == "nosniff"
    assert api.get(path, headers=actor()).status_code == 404
    assert api.get(path, headers=actor("zheng", "b")).status_code == 404
    assert (
        api.get("/api/v1/documents", headers=actor(), params={"knowledge_base_id": kb["id"]}).json()
        == []
    )


def test_same_upload_replayed_and_changed_payload_conflicts(api, actor):
    kb = base(api, actor)
    key = str(uuid.uuid4())
    first = upload(api, actor, kb, key=key)
    second = upload(api, actor, kb, key=key)
    assert first.status_code == 201 and second.status_code == 200
    assert first.json()["uploaded_version"]["id"] == second.json()["uploaded_version"]["id"]
    assert upload(api, actor, kb, key=key, data=b"other content").status_code == 409
    found = api.get(f"/api/v1/knowledge-bases/{kb['id']}/uploads/{key}", headers=actor("zhao"))
    assert found.status_code == 200


def test_new_version_keeps_old_ready_and_grant_revocation_is_immediate(api, actor, seeded_url):
    kb = base(api, actor, ["employee"])
    first = upload(api, actor, kb).json()
    ready(seeded_url, first)
    doc = first["document"]
    key = str(uuid.uuid4())
    second_response = upload(api, actor, kb, document=doc, key=key, data=b"# Updated guide")
    assert second_response.status_code == 201, second_response.text
    second = second_response.json()
    assert second["uploaded_version"]["version_number"] == 2
    assert second["document"]["current_version_id"] == first["uploaded_version"]["id"]
    assert second["document"]["version"] == 2
    assert upload(api, actor, kb, document=doc, key=key, data=b"# Updated guide").status_code == 200
    assert upload(api, actor, kb, document=doc, data=b"stale version upload").status_code == 409
    employee = api.get(f"/api/v1/documents/{doc['id']}", headers=actor()).json()
    assert employee["latest_version"]["id"] == first["uploaded_version"]["id"]
    old_path = f"/api/v1/documents/{doc['id']}/versions/{first['uploaded_version']['id']}/content"
    new_path = f"/api/v1/documents/{doc['id']}/versions/{second['uploaded_version']['id']}/content"
    assert api.get(old_path, headers=actor()).status_code == 200
    assert api.get(new_path, headers=actor()).status_code == 404
    assert (
        api.patch(
            f"/api/v1/knowledge-bases/{kb['id']}",
            headers=actor("zhao"),
            json={"expected_version": 1, "name": kb["name"], "granted_roles": []},
        ).status_code
        == 200
    )
    assert api.get(old_path, headers=actor()).status_code == 404


def test_remove_blocks_download_replay_does_not_resurrect(api, actor):
    kb = base(api, actor)
    key = str(uuid.uuid4())
    result = upload(api, actor, kb, key=key).json()
    doc, version = result["document"], result["uploaded_version"]
    assert (
        api.post(
            f"/api/v1/documents/{doc['id']}/remove",
            headers=actor("zhao"),
            json={"expected_version": doc["version"]},
        ).status_code
        == 200
    )
    assert (
        api.get(
            f"/api/v1/documents/{doc['id']}/versions/{version['id']}/content", headers=actor("zhao")
        ).status_code
        == 404
    )
    replay = upload(api, actor, kb, key=key)
    assert replay.status_code == 200 and replay.json()["document"]["is_removed"]
    assert (
        api.get(
            "/api/v1/documents", headers=actor("zhao"), params={"knowledge_base_id": kb["id"]}
        ).json()
        == []
    )
    assert (
        len(
            api.get(
                "/api/v1/documents",
                headers=actor("zhao"),
                params={"knowledge_base_id": kb["id"], "include_removed": True},
            ).json()
        )
        == 1
    )
    assert upload(api, actor, kb, document=doc).status_code == 404


@pytest.mark.parametrize(
    "filename,data,code",
    [
        ("fake.pdf", b"not a PDF", 422),
        ("bad.docx", b"not a ZIP", 422),
        ("binary.txt", b"\x00binary", 422),
        ("wrong.md", b"%PDF-1.4 fake", 422),
        ("script.exe", b"executable", 422),
        ("../path.txt", b"text", 422),
        ("empty.txt", b"", 413),
        ("empty.md", b"  \n", 422),
        ("large.txt", b"x" * (20 * 1024 * 1024 + 1), 413),
    ],
)
def test_invalid_documents_rejected(api, actor, filename, data, code):
    kb = base(api, actor)
    assert upload(api, actor, kb, filename=filename, data=data).status_code == code


def docx_bytes():
    data = io.BytesIO()
    with ZipFile(data, "w", ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.'
            'wordprocessingml.document.main+xml"/></Types>',
        )
        archive.writestr(
            "_rels/.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="word/document.xml" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"/>'
            "</Relationships>",
        )
        archive.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Guide</w:t></w:r></w:p></w:body></w:document>',
        )
    return data.getvalue()


def test_valid_pdf_docx_and_utf8_uploads(api, actor):
    kb = base(api, actor)
    output = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.write(output)
    for filename, data in (
        ("guide.pdf", output.getvalue()),
        ("guide.docx", docx_bytes()),
        ("手册.txt", "说明：联系服务台".encode()),
    ):
        response = upload(api, actor, kb, filename=filename, data=data)
        assert response.status_code == 201, response.text
        assert response.json()["uploaded_version"]["status"] == "queued"


def test_concurrent_upload_key_creates_one_document_and_version(api, actor):
    kb = base(api, actor)
    key = str(uuid.uuid4())
    headers = actor("zhao")

    def send():
        return api.post(
            f"/api/v1/knowledge-bases/{kb['id']}/documents",
            headers={**headers, "Content-Type": "text/markdown"},
            params={"filename": "test.md", "upload_key": key},
            content=b"# Guide",
        )

    results = parallel(send, send)
    assert sorted(row.status_code for row in results) == [200, 201]
    assert results[0].json()["document"]["id"] == results[1].json()["document"]["id"]


def test_failed_commit_removes_new_file_and_rolls_back_record(api, actor, monkeypatch, seeded_url):
    kb = base(api, actor)
    root = api.app.state.settings.document_root

    def fail(*args, **kwargs):
        raise HTTPException(503, "test-only audit failure")

    with monkeypatch.context() as patch:
        patch.setattr(service, "audit", fail)
        assert upload(api, actor, kb).status_code == 503
    assert list(root.glob("*.bin")) == []
    assert (
        scalar(
            seeded_url,
            "SELECT count(*) FROM knowops.documents WHERE knowledge_base_id=:id",
            id=uuid.UUID(kb["id"]),
        )
        == 0
    )


def test_concurrent_new_versions_require_current_document_version(api, actor):
    kb = base(api, actor)
    doc = upload(api, actor, kb).json()["document"]
    headers = actor("zhao")

    def send():
        return api.post(
            f"/api/v1/documents/{doc['id']}/versions",
            headers={**headers, "Content-Type": "text/markdown"},
            params={
                "filename": "v2.md",
                "upload_key": str(uuid.uuid4()),
                "expected_version": doc["version"],
            },
            content=b"# Version two",
        )

    results = parallel(send, send)
    assert sorted(row.status_code for row in results) == [201, 409]
    assert len(api.get(f"/api/v1/documents/{doc['id']}/versions", headers=headers).json()) == 2


def test_failed_version_upload_preserves_old_source_and_ready_pointer(
    api, actor, monkeypatch, seeded_url
):
    kb = base(api, actor, ["employee"])
    old = upload(api, actor, kb).json()
    ready(seeded_url, old)

    def fail(*args, **kwargs):
        raise HTTPException(503, "test-only audit failure")

    with monkeypatch.context() as patch:
        patch.setattr(service, "audit", fail)
        assert (
            upload(
                api, actor, kb, document=old["document"], data=b"# Failed new version"
            ).status_code
            == 503
        )
    doc = api.get(f"/api/v1/documents/{old['document']['id']}", headers=actor("zhao")).json()
    assert doc["version"] == 1 and doc["current_version_id"] == old["uploaded_version"]["id"]
    assert len(list(api.app.state.settings.document_root.glob("*.bin"))) == 1
    assert (
        api.get(
            f"/api/v1/documents/{doc['id']}/versions/{old['uploaded_version']['id']}/content",
            headers=actor(),
        ).status_code
        == 200
    )


def test_encrypted_pdf_is_rejected(api, actor):
    kb = base(api, actor)
    writer, output = PdfWriter(), io.BytesIO()
    writer.add_blank_page(width=100, height=100)
    writer.encrypt("test-password", algorithm="RC4-128")
    writer.write(output)
    response = upload(api, actor, kb, filename="encrypted.pdf", data=output.getvalue())
    assert response.status_code == 422 and "加密" in response.text


def test_docx_external_entities_are_rejected_without_extraction(api, actor):
    kb = base(api, actor)
    output = io.BytesIO()
    with ZipFile(io.BytesIO(docx_bytes())) as source, ZipFile(output, "w", ZIP_DEFLATED) as target:
        for item in source.infolist():
            content = source.read(item.filename)
            if item.filename == "word/document.xml":
                content = (
                    b'<!DOCTYPE document [<!ENTITY data SYSTEM "file:///not-available">]>'
                    b'<w:document xmlns:w="http://schemas.openxmlformats.org/'
                    b'wordprocessingml/2006/main"><w:body>&data;</w:body></w:document>'
                )
            target.writestr(item.filename, content)
    assert upload(api, actor, kb, filename="bad.docx", data=output.getvalue()).status_code == 422
