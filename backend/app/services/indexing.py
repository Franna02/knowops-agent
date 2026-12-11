"""Durable version queue: lease -> extract/embed -> atomically publish chunks."""

import hashlib
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select
from starlette.concurrency import run_in_threadpool

from app.models import Document, DocumentChunk, DocumentVersion, Organization
from app.services.embeddings import DIMENSIONS, MODEL_ID
from app.services.files import storage_path
from app.services.text_processing import ProcessingError, extract, split


async def claim(database):
    async with database.sessions() as db, db.begin():
        version = await db.scalar(
            select(DocumentVersion)
            .join(Document, Document.id == DocumentVersion.document_id)
            .join(Organization, Organization.id == Document.organization_id)
            .where(
                Document.is_removed.is_(False),
                Organization.is_active.is_(True),
                or_(
                    DocumentVersion.status == "queued",
                    (DocumentVersion.status == "processing")
                    & (DocumentVersion.lease_expires_at < datetime.now(UTC)),
                ),
            )
            .order_by(DocumentVersion.created_at, DocumentVersion.id)
            .with_for_update(skip_locked=True, of=DocumentVersion)
            .limit(1)
        )
        if version is None:
            return None
        version.status, version.error_code = "processing", None
        version.lease_token = uuid.uuid4()
        version.lease_expires_at = datetime.now(UTC) + timedelta(minutes=30)
        return version


def prepare(version, root, embedder):
    data = storage_path(root, version.storage_key).read_bytes()
    if len(data) != version.size_bytes or hashlib.sha256(data).hexdigest() != version.sha256:
        raise ProcessingError("SOURCE_INTEGRITY_ERROR")
    chunks = split(extract(data, version.filename, version.media_type))
    vectors = embedder.encode([chunk["content"] for chunk in chunks])
    if len(vectors) != len(chunks):
        raise ProcessingError("EMBEDDING_UNAVAILABLE")
    return chunks, vectors


async def finish(database, job, chunks=None, vectors=None, error=None):
    async with database.sessions() as db, db.begin():
        # Same lock order as UI mutations: org -> document -> version.
        org_active = await db.scalar(
            select(Organization.is_active)
            .where(Organization.id == job.organization_id)
            .with_for_update(read=True)
        )
        doc = await db.scalar(
            select(Document)
            .where(Document.id == job.document_id, Document.organization_id == job.organization_id)
            .with_for_update()
        )
        version = await db.scalar(
            select(DocumentVersion).where(DocumentVersion.id == job.id).with_for_update()
        )
        if version.status != "processing" or version.lease_token != job.lease_token:
            return False  # A recovered worker owns the new lease.
        if doc.is_removed or not org_active:
            error = "DOCUMENT_UNAVAILABLE"
        if error:
            version.status, version.error_code = "failed", error
        else:
            # Chunks and ready status commit together; failed/leased jobs have no
            # partial chunks to delete. Never mutate a published version's sources.
            db.add_all(
                [
                    DocumentChunk(
                        organization_id=version.organization_id,
                        document_version_id=version.id,
                        **chunk,
                        embedding=vector,
                        embedding_model=MODEL_ID,
                        embedding_dimensions=DIMENSIONS,
                    )
                    for chunk, vector in zip(chunks, vectors, strict=True)
                ]
            )
            version.status, version.error_code = "ready", None
            version.chunk_count, version.processed_at = len(chunks), datetime.now(UTC)
            current_number = (
                await db.scalar(
                    select(DocumentVersion.version_number).where(
                        DocumentVersion.id == doc.current_version_id
                    )
                )
                if doc.current_version_id
                else 0
            )
            if version.version_number > (current_number or 0):
                doc.current_version_id = version.id
                doc.version += 1
        version.lease_token, version.lease_expires_at = None, None
        return True


async def process_one(database, settings, embedder):
    job = await claim(database)
    if job is None:
        return False
    try:
        chunks, vectors = await run_in_threadpool(prepare, job, settings.document_root, embedder)
    except ProcessingError as exc:
        await finish(database, job, error=exc.code)
    except FileNotFoundError:
        await finish(database, job, error="SOURCE_MISSING")
    except Exception:
        # Do not expose source text, paths, or third-party errors to clients/logs.
        await finish(database, job, error="PROCESSING_FAILED")
    else:
        await finish(database, job, chunks, vectors)
    return True
