import hashlib
import json
import uuid

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from starlette.concurrency import run_in_threadpool

from app.api.access import NOT_FOUND, knowledge_scope
from app.models import AuditEvent, Document, DocumentVersion, KnowledgeBase, KnowledgeBaseRoleGrant
from app.services.document_files import validate_document
from app.services.files import storage_path
from app.services.tickets import require_role, transaction


def fingerprint(fields):
    return hashlib.sha256(
        json.dumps(fields, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def audit(db, context, action, kind, resource_id, details):
    db.add(
        AuditEvent(
            organization_id=context.organization.id,
            actor_membership_id=context.membership.id,
            action=action,
            resource_type=kind,
            resource_id=resource_id,
            details=details,
        )
    )


async def get_base(db, context, base_id, *, lock=False):
    query = select(KnowledgeBase).where(*knowledge_scope(context), KnowledgeBase.id == base_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    base = await db.scalar(query)
    if base is None:
        raise HTTPException(404, NOT_FOUND)
    return base


def document_query(context, *, include_removed=False):
    query = (
        select(Document)
        .join(
            KnowledgeBase,
            (KnowledgeBase.id == Document.knowledge_base_id)
            & (KnowledgeBase.organization_id == Document.organization_id),
        )
        .where(*knowledge_scope(context))
    )
    if not include_removed:
        query = query.where(Document.is_removed.is_(False))
    if "admin" not in context.roles:
        query = query.where(
            Document.current_version_id.in_(
                select(DocumentVersion.id).where(
                    DocumentVersion.organization_id == context.organization.id,
                    DocumentVersion.status == "ready",
                )
            )
        )
    return query


def version_view(row):
    if row is None:
        return None
    return {
        "id": row.id,
        "version_number": row.version_number,
        "status": row.status,
        "filename": row.filename,
        "media_type": row.media_type,
        "size_bytes": row.size_bytes,
        "created_at": row.created_at,
        "error_code": row.error_code,
        "chunk_count": row.chunk_count,
        "processed_at": row.processed_at,
    }


async def document_view(db, context, row):
    current = (
        await db.scalar(
            select(DocumentVersion).where(
                DocumentVersion.organization_id == context.organization.id,
                DocumentVersion.document_id == row.id,
                DocumentVersion.id == row.current_version_id,
            )
        )
        if row.current_version_id
        else None
    )
    latest = (
        await db.scalar(
            select(DocumentVersion)
            .where(
                DocumentVersion.organization_id == context.organization.id,
                DocumentVersion.document_id == row.id,
            )
            .order_by(DocumentVersion.version_number.desc())
            .limit(1)
        )
        if "admin" in context.roles
        else current
    )
    return {
        "id": row.id,
        "title": row.title,
        "knowledge_base_id": row.knowledge_base_id,
        "current_version_id": row.current_version_id,
        "version": row.version,
        "is_removed": row.is_removed,
        "removed_at": row.removed_at,
        "created_at": row.created_at,
        "current_version": version_view(current),
        "latest_version": version_view(latest),
    }


async def base_view(db, context, row):
    roles = list(
        (
            await db.scalars(
                select(KnowledgeBaseRoleGrant.role)
                .where(
                    KnowledgeBaseRoleGrant.organization_id == context.organization.id,
                    KnowledgeBaseRoleGrant.knowledge_base_id == row.id,
                )
                .order_by(KnowledgeBaseRoleGrant.role)
            )
        ).all()
    )
    count = await db.scalar(
        select(func.count()).select_from(
            document_query(context).where(Document.knowledge_base_id == row.id).subquery()
        )
    )
    return {
        "id": row.id,
        "name": row.name,
        "slug": row.slug,
        "version": row.version,
        "granted_roles": roles,
        "document_count": count,
        "created_at": row.created_at,
    }


async def create_base(db, context, body):
    digest = fingerprint({"name": body.name, "granted_roles": body.granted_roles})
    async with transaction(db, context):
        require_role(context, "admin")
        inserted = await db.scalar(
            insert(KnowledgeBase)
            .values(
                organization_id=context.organization.id,
                created_by_membership_id=context.membership.id,
                name=body.name,
                slug="kb-" + uuid.uuid4().hex[:20],
                creation_key=body.submission_key,
                creation_fingerprint=digest,
            )
            .on_conflict_do_nothing(
                index_elements=["organization_id", "created_by_membership_id", "creation_key"]
            )
            .returning(KnowledgeBase.id)
        )
        base = await db.scalar(
            select(KnowledgeBase).where(
                KnowledgeBase.organization_id == context.organization.id,
                KnowledgeBase.created_by_membership_id == context.membership.id,
                KnowledgeBase.creation_key == body.submission_key,
            )
        )
        if inserted is None:
            if base.creation_fingerprint != digest:
                raise HTTPException(409, "创建标识已用于其他内容，请为新的知识库重新提交")
        else:
            for role in body.granted_roles:
                db.add(
                    KnowledgeBaseRoleGrant(
                        organization_id=context.organization.id,
                        knowledge_base_id=base.id,
                        role=role,
                    )
                )
            audit(
                db,
                context,
                "knowledge_base.created",
                "knowledge_base",
                base.id,
                {"granted_roles": body.granted_roles, "version": base.version},
            )
            await db.flush()
        result = await base_view(db, context, base)
    return result, inserted is not None


async def update_base(db, context, base_id, body):
    async with transaction(db, context):
        require_role(context, "admin")
        base = await get_base(db, context, base_id, lock=True)
        if base.version != body.expected_version:
            raise HTTPException(409, "知识库已更新，请刷新后重试")
        before = await base_view(db, context, base)
        if base.name == body.name and before["granted_roles"] == body.granted_roles:
            raise HTTPException(409, "名称和授权未变化")
        await db.execute(
            delete(KnowledgeBaseRoleGrant).where(
                KnowledgeBaseRoleGrant.organization_id == context.organization.id,
                KnowledgeBaseRoleGrant.knowledge_base_id == base.id,
            )
        )
        for role in body.granted_roles:
            db.add(
                KnowledgeBaseRoleGrant(
                    organization_id=context.organization.id, knowledge_base_id=base.id, role=role
                )
            )
        base.name = body.name
        base.version += 1
        await db.flush()
        audit(
            db,
            context,
            "knowledge_base.updated",
            "knowledge_base",
            base.id,
            {
                "before_roles": before["granted_roles"],
                "granted_roles": body.granted_roles,
                "version": base.version,
            },
        )
        result = await base_view(db, context, base)
    return result


async def get_document(db, context, document_id, *, removed=False, lock=False):
    query = document_query(context, include_removed=removed).where(Document.id == document_id)
    if lock:
        query = query.with_for_update(of=Document).execution_options(populate_existing=True)
    row = await db.scalar(query)
    if row is None:
        raise HTTPException(404, NOT_FOUND)
    return row


async def upload_document(
    db, context, root, base_id, document_id, key, expected_version, title, filename, declared, data
):
    media = await run_in_threadpool(validate_document, data, filename, declared)
    title = title.strip() if title is not None else filename
    if not 1 <= len(title) <= 255:
        raise HTTPException(422, "文档标题需为 1 至 255 字")
    digest = fingerprint(
        {
            "knowledge_base_id": str(base_id),
            "document_id": str(document_id) if document_id else None,
            "filename": filename,
            "title": title if document_id is None else None,
            "sha256": hashlib.sha256(data).hexdigest(),
            "expected_version": expected_version,
        }
    )
    path = None
    try:
        async with transaction(db, context):
            require_role(context, "admin")
            await get_base(db, context, base_id, lock=True)
            previous = await db.scalar(
                select(DocumentVersion).where(
                    DocumentVersion.organization_id == context.organization.id,
                    DocumentVersion.uploaded_by_membership_id == context.membership.id,
                    DocumentVersion.upload_key == key,
                )
            )
            if previous is not None:
                if previous.upload_fingerprint != digest:
                    raise HTTPException(409, "上传标识已用于其他内容，请新建上传请求")
                doc = await get_document(db, context, previous.document_id, removed=True)
                result = {
                    "document": await document_view(db, context, doc),
                    "uploaded_version": version_view(previous),
                }
                return result, False
            if document_id is None:
                doc = Document(
                    organization_id=context.organization.id,
                    knowledge_base_id=base_id,
                    title=title,
                    uploaded_by_membership_id=context.membership.id,
                )
                db.add(doc)
                await db.flush()
                number = 1
            else:
                doc = await get_document(db, context, document_id, lock=True)
                if doc.version != expected_version:
                    raise HTTPException(409, "文档已更新，请刷新后重试")
                number = (
                    await db.scalar(
                        select(func.max(DocumentVersion.version_number)).where(
                            DocumentVersion.organization_id == context.organization.id,
                            DocumentVersion.document_id == document_id,
                        )
                    )
                    or 0
                ) + 1
                doc.version += 1
            storage_key = uuid.uuid4().hex + ".bin"
            await run_in_threadpool(root.mkdir, parents=True, exist_ok=True)
            path = storage_path(root, storage_key)
            await run_in_threadpool(path.write_bytes, data)
            version = DocumentVersion(
                organization_id=context.organization.id,
                document_id=doc.id,
                version_number=number,
                status="queued",
                filename=filename,
                storage_key=storage_key,
                media_type=media,
                size_bytes=len(data),
                sha256=hashlib.sha256(data).hexdigest(),
                upload_key=key,
                upload_fingerprint=digest,
                uploaded_by_membership_id=context.membership.id,
            )
            db.add(version)
            await db.flush()
            audit(
                db,
                context,
                "document.uploaded",
                "document",
                doc.id,
                {
                    "document_version_id": str(version.id),
                    "version_number": number,
                    "status": "queued",
                },
            )
            result = {
                "document": await document_view(db, context, doc),
                "uploaded_version": version_view(version),
            }
        return result, True
    except Exception as error:
        if path is not None:
            path.unlink(missing_ok=True)
        if isinstance(error, OSError):
            raise HTTPException(503, "文档存储暂不可用，请稍后重试") from error
        raise
