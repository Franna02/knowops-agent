import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Query, Request, Response
from sqlalchemy import or_, select
from starlette.concurrency import run_in_threadpool

from app.api.access import AdminDep, ContextDep, SessionDep, knowledge_scope
from app.models import Document, DocumentVersion, KnowledgeBase
from app.schemas.knowledge import (
    CreateKnowledgeBase,
    DocumentVersionView,
    DocumentView,
    KnowledgeBaseView,
    KnowledgeUploadResult,
    UpdateKnowledgeBase,
)
from app.schemas.tickets import VersionCommand
from app.services import knowledge as service
from app.services.document_files import MAX_BYTES
from app.services.files import content
from app.services.tickets import require_role, transaction

router = APIRouter(
    prefix="/api/v1",
    tags=["knowledge"],
    responses={
        401: {"description": "未登录或身份已失效"},
        403: {"description": "当前角色无权执行操作"},
        404: {"description": "资源不存在或无权访问"},
        409: {"description": "版本、提交内容或并发状态冲突"},
        413: {"description": "文件为空或超出上限"},
        422: {"description": "字段或文件格式不合法"},
    },
)
BINARY_BODY = {
    "requestBody": {
        "required": True,
        "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}},
    }
}


@router.get("/knowledge-bases", response_model=list[KnowledgeBaseView])
async def bases(
    context: ContextDep,
    db: SessionDep,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    q: str = Query("", max_length=120),
):
    query = select(KnowledgeBase).where(*knowledge_scope(context))
    if q.strip():
        query = query.where(
            or_(
                KnowledgeBase.name.icontains(q.strip(), autoescape=True),
                KnowledgeBase.slug.icontains(q.strip(), autoescape=True),
            )
        )
    rows = (
        await db.scalars(
            query.order_by(KnowledgeBase.created_at.desc(), KnowledgeBase.id)
            .offset(offset)
            .limit(limit)
        )
    ).all()
    return [await service.base_view(db, context, row) for row in rows]


@router.post(
    "/knowledge-bases",
    status_code=201,
    response_model=KnowledgeBaseView,
    responses={200: {"model": KnowledgeBaseView, "description": "相同创建请求重试的原结果"}},
)
async def create(body: CreateKnowledgeBase, response: Response, context: AdminDep, db: SessionDep):
    result, created = await service.create_base(db, context, body)
    response.status_code = 201 if created else 200
    return result


@router.get("/knowledge-bases/{base_id}", response_model=KnowledgeBaseView)
async def base_detail(base_id: uuid.UUID, context: ContextDep, db: SessionDep):
    return await service.base_view(db, context, await service.get_base(db, context, base_id))


@router.patch("/knowledge-bases/{base_id}", response_model=KnowledgeBaseView)
async def update(base_id: uuid.UUID, body: UpdateKnowledgeBase, context: AdminDep, db: SessionDep):
    return await service.update_base(db, context, base_id, body)


@router.get("/documents", response_model=list[DocumentView])
async def documents(
    context: ContextDep,
    db: SessionDep,
    knowledge_base_id: uuid.UUID | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    q: str = Query("", max_length=255),
    include_removed: bool = False,
):
    if include_removed and "admin" not in context.roles:
        raise HTTPException(403, "仅管理员可查看移除记录")
    if knowledge_base_id:
        await service.get_base(db, context, knowledge_base_id)
    query = service.document_query(context, include_removed=include_removed)
    if knowledge_base_id:
        query = query.where(Document.knowledge_base_id == knowledge_base_id)
    if q.strip():
        query = query.where(Document.title.icontains(q.strip(), autoescape=True))
    rows = (
        await db.scalars(
            query.order_by(Document.created_at.desc(), Document.id).offset(offset).limit(limit)
        )
    ).all()
    return [await service.document_view(db, context, row) for row in rows]


@router.get("/documents/{document_id}", response_model=DocumentView)
async def document_detail(document_id: uuid.UUID, context: ContextDep, db: SessionDep):
    return await service.document_view(
        db, context, await service.get_document(db, context, document_id)
    )


async def read_upload(request):
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_BYTES:
            raise HTTPException(413, "每份文档不能超过 20 MB")
    return bytes(body)


@router.post(
    "/knowledge-bases/{base_id}/documents",
    status_code=201,
    response_model=KnowledgeUploadResult,
    responses={200: {"model": KnowledgeUploadResult, "description": "重复上传返回原记录"}},
    openapi_extra=BINARY_BODY,
    summary="上传文档原始二进制体，保存为待解析版本",
)
async def upload_new(
    base_id: uuid.UUID,
    request: Request,
    response: Response,
    context: AdminDep,
    db: SessionDep,
    upload_key: uuid.UUID,
    filename: str = Query(min_length=1, max_length=255),
    title: str | None = Query(None, min_length=1, max_length=255),
):
    await service.get_base(db, context, base_id)
    result, created = await service.upload_document(
        db,
        context,
        request.app.state.settings.document_root,
        base_id,
        None,
        upload_key,
        None,
        title,
        filename.strip(),
        request.headers.get("content-type", "application/octet-stream")
        .split(";")[0]
        .strip()
        .lower(),
        await read_upload(request),
    )
    response.status_code = 201 if created else 200
    return result


@router.post(
    "/documents/{document_id}/versions",
    status_code=201,
    response_model=KnowledgeUploadResult,
    responses={200: {"model": KnowledgeUploadResult, "description": "重复上传返回原记录"}},
    openapi_extra=BINARY_BODY,
    summary="上传新版本，保留原有可用版本",
)
async def upload_version(
    document_id: uuid.UUID,
    request: Request,
    response: Response,
    context: AdminDep,
    db: SessionDep,
    upload_key: uuid.UUID,
    filename: str = Query(min_length=1, max_length=255),
    expected_version: int = Query(ge=1),
):
    base_id = await db.scalar(
        select(Document.knowledge_base_id).where(
            Document.organization_id == context.organization.id, Document.id == document_id
        )
    )
    if base_id is None:
        raise HTTPException(404, "资源不存在或无权访问")
    result, created = await service.upload_document(
        db,
        context,
        request.app.state.settings.document_root,
        base_id,
        document_id,
        upload_key,
        expected_version,
        None,
        filename.strip(),
        request.headers.get("content-type", "application/octet-stream")
        .split(";")[0]
        .strip()
        .lower(),
        await read_upload(request),
    )
    response.status_code = 201 if created else 200
    return result


@router.get(
    "/knowledge-bases/{base_id}/uploads/{upload_key}",
    response_model=KnowledgeUploadResult,
    summary="按本人上传标识找回上传结果",
)
async def upload_result(
    base_id: uuid.UUID, upload_key: uuid.UUID, context: AdminDep, db: SessionDep
):
    await service.get_base(db, context, base_id)
    row = (
        await db.execute(
            select(DocumentVersion, Document)
            .join(
                Document,
                (Document.id == DocumentVersion.document_id)
                & (Document.organization_id == DocumentVersion.organization_id),
            )
            .where(
                DocumentVersion.organization_id == context.organization.id,
                DocumentVersion.uploaded_by_membership_id == context.membership.id,
                DocumentVersion.upload_key == upload_key,
                Document.knowledge_base_id == base_id,
            )
        )
    ).first()
    if row is None:
        raise HTTPException(404, "尚未查询到上传结果")
    return {
        "document": await service.document_view(db, context, row[1]),
        "uploaded_version": service.version_view(row[0]),
    }


@router.get("/documents/{document_id}/versions", response_model=list[DocumentVersionView])
async def versions(
    document_id: uuid.UUID,
    context: ContextDep,
    db: SessionDep,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    doc = await service.get_document(db, context, document_id)
    query = select(DocumentVersion).where(
        DocumentVersion.organization_id == context.organization.id,
        DocumentVersion.document_id == document_id,
    )
    if "admin" not in context.roles:
        query = query.where(
            DocumentVersion.id == doc.current_version_id, DocumentVersion.status == "ready"
        )
    rows = (
        await db.scalars(
            query.order_by(DocumentVersion.version_number.desc()).offset(offset).limit(limit)
        )
    ).all()
    return [service.version_view(row) for row in rows]


@router.get(
    "/documents/{document_id}/versions/{version_id}/content",
    response_class=Response,
    responses={
        200: {
            "description": "授权范围内的原始文件",
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            },
        }
    },
)
async def source(
    document_id: uuid.UUID,
    version_id: uuid.UUID,
    request: Request,
    context: ContextDep,
    db: SessionDep,
):
    doc = await service.get_document(db, context, document_id)
    if "admin" not in context.roles and version_id != doc.current_version_id:
        raise HTTPException(404, "资源不存在或无权访问")
    row = await db.scalar(
        select(DocumentVersion).where(
            DocumentVersion.organization_id == context.organization.id,
            DocumentVersion.document_id == document_id,
            DocumentVersion.id == version_id,
        )
    )
    if row is None:
        raise HTTPException(404, "资源不存在或无权访问")
    return await run_in_threadpool(content, request.app.state.settings.document_root, row)


@router.post("/documents/{document_id}/remove", summary="移除文档，阻止后续读取和检索")
async def remove(document_id: uuid.UUID, body: VersionCommand, context: AdminDep, db: SessionDep):
    async with transaction(db, context):
        require_role(context, "admin")
        base_id = await db.scalar(
            select(Document.knowledge_base_id).where(
                Document.organization_id == context.organization.id, Document.id == document_id
            )
        )
        if base_id is None:
            raise HTTPException(404, "资源不存在或无权访问")
        await service.get_base(db, context, base_id, lock=True)
        doc = await service.get_document(db, context, document_id, removed=True, lock=True)
        if doc.version != body.expected_version:
            raise HTTPException(409, "文档已更新，请刷新后重试")
        if doc.is_removed:
            raise HTTPException(409, "文档已移除")
        doc.is_removed = True
        doc.removed_at = datetime.now(UTC)
        await db.flush()
        service.audit(db, context, "document.removed", "document", doc.id, {"version": doc.version})
    return {"id": doc.id, "is_removed": True, "version": doc.version}
