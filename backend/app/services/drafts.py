import uuid
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import select

from app.api.access import NOT_FOUND
from app.models import AgentRun, DraftApproval, DraftRevision, Ticket, TicketAttachment, TicketDraft
from app.schemas.agent import TicketFields, complete
from app.services.files import claimed_manifest
from app.services.tickets import record


async def owned(db, ctx, draft_id):
    row = await db.scalar(
        select(TicketDraft)
        .where(
            TicketDraft.id == draft_id,
            TicketDraft.organization_id == ctx.organization.id,
            TicketDraft.owner_membership_id == ctx.membership.id,
        )
        .with_for_update()
    )
    if row is None:
        raise HTTPException(404, NOT_FOUND)
    return row


async def revision(db, draft):
    return (
        await db.get(DraftRevision, draft.current_revision_id)
        if draft.current_revision_id
        else None
    )


async def finish_waiting_runs(db, draft, status, error_code=None):
    rows = (
        await db.scalars(
            select(AgentRun).where(
                AgentRun.organization_id == draft.organization_id,
                AgentRun.owner_membership_id == draft.owner_membership_id,
                AgentRun.result["draft_id"].astext == str(draft.id),
                AgentRun.status.in_(["waiting_input", "waiting_confirmation"]),
            )
        )
    ).all()
    for row in rows:
        row.status, row.error_code = status, error_code


async def expire(db, draft):
    rev = await revision(db, draft)
    if (
        draft.status in {"collecting", "pending_confirmation"}
        and rev
        and rev.expires_at <= datetime.now(UTC)
    ):
        draft.status = "expired"
        await finish_waiting_runs(db, draft, "failed", "draft_expired")
        await db.flush()
    return rev


async def revise(db, ctx, draft, fields, ids):
    previous = await expire(db, draft)
    if draft.status not in {"collecting", "pending_confirmation"}:
        raise HTTPException(409, "草稿已提交、取消或过期，请新建报修会话")
    if len(set(ids)) != len(ids):
        raise HTTPException(422, "附件不能重复")
    uploads, manifest = await claimed_manifest(db, ctx, ids)
    if any(u.ticket_id is not None or u.expires_at <= datetime.now(UTC) for u in uploads):
        raise HTTPException(409, "附件已使用或过期，请重新上传")
    fields = {k: v.strip() if isinstance(v, str) else v for k, v in fields.items()}
    rev = DraftRevision(
        organization_id=ctx.organization.id,
        draft_id=draft.id,
        revision_number=previous.revision_number + 1 if previous else 1,
        **fields,
        attachments=manifest,
        attachment_ids=[str(i) for i in ids],
    )
    db.add(rev)
    await db.flush()
    draft.current_revision_id = rev.id
    draft.status = "pending_confirmation" if complete(fields) else "collecting"
    await db.flush()
    return rev


async def view(db, draft):
    rev = await revision(db, draft)
    ticket = await db.scalar(
        select(Ticket).where(
            Ticket.draft_id == draft.id, Ticket.organization_id == draft.organization_id
        )
    )
    return {
        "id": draft.id,
        "conversation_id": draft.conversation_id,
        "status": draft.status,
        "ticket_id": ticket.id if ticket else None,
        "ticket_number": ticket.ticket_number if ticket else None,
        "revision": None
        if rev is None
        else {
            "id": rev.id,
            "number": rev.revision_number,
            **{k: getattr(rev, k) for k in TicketFields.model_fields},
            "attachment_ids": rev.attachment_ids,
            "expires_at": rev.expires_at,
            "attachments": [
                {k: a[k] for k in ("filename", "media_type", "size_bytes")} for a in rev.attachments
            ],
        },
    }


async def confirm(db, ctx, draft, revision_id):
    previous = await db.scalar(
        select(Ticket).where(
            Ticket.draft_id == draft.id, Ticket.organization_id == ctx.organization.id
        )
    )
    if previous:
        if previous.draft_revision_id != revision_id:
            raise HTTPException(409, "确认版本与已创建工单不一致")
        return previous
    rev = await expire(db, draft)
    if draft.status != "pending_confirmation" or not rev or rev.id != revision_id:
        raise HTTPException(409, "草稿已修改、过期或不可提交，请刷新并重新确认")
    uploads, manifest = await claimed_manifest(db, ctx, [uuid.UUID(i) for i in rev.attachment_ids])
    if manifest != rev.attachments or any(
        u.ticket_id or u.expires_at <= datetime.now(UTC) for u in uploads
    ):
        raise HTTPException(409, "附件已失效，请重新上传并生成新草稿版本")
    approval = DraftApproval(
        organization_id=ctx.organization.id,
        draft_id=draft.id,
        revision_id=rev.id,
        actor_membership_id=ctx.membership.id,
        decision="approved",
    )
    db.add(approval)
    await db.flush()
    ticket = Ticket(
        organization_id=ctx.organization.id,
        submitted_by_membership_id=ctx.membership.id,
        submission_key=draft.id,
        source="agent",
        draft_id=draft.id,
        draft_revision_id=rev.id,
        draft_approval_id=approval.id,
        **{k: getattr(rev, k) for k in TicketFields.model_fields},
        attachments=manifest,
        status="pending",
        version=1,
    )
    db.add(ticket)
    await db.flush()  # PostgreSQL validates the full approved snapshot and marks draft submitted.
    for index, (upload, metadata) in enumerate(zip(uploads, manifest, strict=True), 1):
        upload.ticket_id = ticket.id
        db.add(
            TicketAttachment(
                organization_id=ctx.organization.id, ticket_id=ticket.id, ordinal=index, **metadata
            )
        )
    await record(db, ctx, ticket, "created", {"source": "agent", "draft_id": str(draft.id)})
    await db.refresh(draft)
    await finish_waiting_runs(db, draft, "succeeded")
    return ticket
