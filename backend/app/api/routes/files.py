import hashlib
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import func, select
from starlette.concurrency import run_in_threadpool

from app.api.access import ContextDep, SessionDep
from app.models import Membership, TicketAttachment, UploadedFile
from app.services import files
from app.services.tickets import get_ticket, transaction

router = APIRouter(prefix="/api/v1", tags=["attachments"])


@router.post("/uploads", status_code=201, summary="暂存一张 PNG/JPG 图片，原始二进制请求体")
async def upload(
    request: Request,
    context: ContextDep,
    db: SessionDep,
    filename: str = Query(min_length=1, max_length=255),
):
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > files.MAX_BYTES:
            raise HTTPException(413, "每张图片不能超过 5 MB")
    media = await run_in_threadpool(
        files.validate_image,
        bytes(data),
        filename.strip(),
        request.headers.get("content-type", "application/octet-stream").split(";")[0],
    )
    key = uuid.uuid4().hex + ".bin"
    root = request.app.state.settings.upload_root
    path = files.storage_path(root, key)
    written = False
    try:
        async with transaction(db, context):
            # Serialize a member's upload quota checks across tabs and workers.
            await db.scalar(
                select(Membership.id)
                .where(Membership.id == context.membership.id)
                .with_for_update()
            )
            count = await db.scalar(
                select(func.count())
                .select_from(UploadedFile)
                .where(
                    UploadedFile.organization_id == context.organization.id,
                    UploadedFile.owner_membership_id == context.membership.id,
                    UploadedFile.ticket_id.is_(None),
                    UploadedFile.expires_at > datetime.now(UTC),
                )
            )
            if count >= 30:
                raise HTTPException(409, "暂存附件过多，请稍后重试或联系管理员清理")
            await run_in_threadpool(root.mkdir, parents=True, exist_ok=True)
            await run_in_threadpool(path.write_bytes, data)
            written = True
            row = UploadedFile(
                organization_id=context.organization.id,
                owner_membership_id=context.membership.id,
                filename=filename.strip(),
                storage_key=key,
                media_type=media,
                size_bytes=len(data),
                sha256=hashlib.sha256(data).hexdigest(),
                expires_at=datetime.now(UTC) + timedelta(hours=24),
            )
            db.add(row)
            await db.flush()
        return files.upload_view(row)
    except OSError as error:
        if written:
            path.unlink(missing_ok=True)
        raise HTTPException(503, "附件存储暂不可用") from error
    except Exception:
        if written:
            path.unlink(missing_ok=True)
        raise


async def owned(db, context, file_id):
    row = await db.scalar(
        select(UploadedFile).where(
            UploadedFile.id == file_id,
            UploadedFile.organization_id == context.organization.id,
            UploadedFile.owner_membership_id == context.membership.id,
        )
    )
    if row is None or (row.ticket_id is None and row.expires_at <= datetime.now(UTC)):
        raise HTTPException(404, "附件不存在或无权访问")
    return row


@router.get("/uploads/{file_id}")
async def upload_metadata(file_id: uuid.UUID, context: ContextDep, db: SessionDep):
    return files.upload_view(await owned(db, context, file_id))


@router.get("/uploads/{file_id}/content")
async def upload_content(file_id: uuid.UUID, request: Request, context: ContextDep, db: SessionDep):
    row = await owned(db, context, file_id)
    return await run_in_threadpool(files.content, request.app.state.settings.upload_root, row)


@router.get("/tickets/{ticket_id}/attachments")
async def attachments(ticket_id: uuid.UUID, context: ContextDep, db: SessionDep):
    await get_ticket(db, context, ticket_id)
    rows = (
        await db.scalars(
            select(TicketAttachment)
            .where(
                TicketAttachment.organization_id == context.organization.id,
                TicketAttachment.ticket_id == ticket_id,
            )
            .order_by(TicketAttachment.ordinal)
        )
    ).all()
    return [
        {
            "id": row.id,
            "filename": row.filename,
            "media_type": row.media_type,
            "size_bytes": row.size_bytes,
        }
        for row in rows
    ]


@router.get("/tickets/{ticket_id}/attachments/{attachment_id}/content")
async def download(
    ticket_id: uuid.UUID,
    attachment_id: uuid.UUID,
    request: Request,
    context: ContextDep,
    db: SessionDep,
):
    await get_ticket(db, context, ticket_id)
    row = await db.scalar(
        select(TicketAttachment).where(
            TicketAttachment.organization_id == context.organization.id,
            TicketAttachment.ticket_id == ticket_id,
            TicketAttachment.id == attachment_id,
        )
    )
    if row is None:
        raise HTTPException(404, "附件不存在或无权访问")
    return await run_in_threadpool(files.content, request.app.state.settings.upload_root, row)
