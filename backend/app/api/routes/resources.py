import uuid

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from app.api.access import (
    NOT_FOUND,
    ContextDep,
    SessionDep,
)
from app.models import (
    Conversation,
    DraftRevision,
    Message,
    TicketDraft,
)

router = APIRouter(prefix="/api/v1", tags=["protected resources"])


def missing():
    raise HTTPException(404, NOT_FOUND)


@router.get("/conversations")
async def conversations(context: ContextDep, db: SessionDep):
    rows = await db.scalars(
        select(Conversation)
        .where(
            Conversation.organization_id == context.organization.id,
            Conversation.owner_membership_id == context.membership.id,
        )
        .order_by(Conversation.created_at.desc(), Conversation.id)
        .limit(100)
    )
    return [{"id": r.id, "title": r.title, "is_archived": r.is_archived} for r in rows]


async def owned_conversation(conversation_id, context, db):
    row = await db.scalar(
        select(Conversation).where(
            Conversation.organization_id == context.organization.id,
            Conversation.owner_membership_id == context.membership.id,
            Conversation.id == conversation_id,
        )
    )
    return row if row else missing()


@router.get("/conversations/{conversation_id}")
async def conversation_detail(conversation_id: uuid.UUID, context: ContextDep, db: SessionDep):
    row = await owned_conversation(conversation_id, context, db)
    return {"id": row.id, "title": row.title, "is_archived": row.is_archived}


@router.get("/conversations/{conversation_id}/messages")
async def conversation_messages(
    conversation_id: uuid.UUID,
    context: ContextDep,
    db: SessionDep,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    await owned_conversation(conversation_id, context, db)
    rows = await db.scalars(
        select(Message)
        .where(
            Message.organization_id == context.organization.id,
            Message.conversation_id == conversation_id,
        )
        .order_by(Message.created_at, Message.id)
        .offset(offset)
        .limit(limit)
    )
    return [
        {"id": r.id, "role": r.role, "content": r.content, "created_at": r.created_at} for r in rows
    ]


def draft_query(context):
    return select(TicketDraft).where(
        TicketDraft.organization_id == context.organization.id,
        TicketDraft.owner_membership_id == context.membership.id,
    )


@router.get("/drafts")
async def drafts(context: ContextDep, db: SessionDep):
    rows = await db.scalars(
        draft_query(context).order_by(TicketDraft.created_at.desc(), TicketDraft.id).limit(100)
    )
    return [
        {"id": r.id, "status": r.status, "current_revision_id": r.current_revision_id} for r in rows
    ]


@router.get("/drafts/{draft_id}")
async def draft_detail(draft_id: uuid.UUID, context: ContextDep, db: SessionDep):
    row = await db.scalar(draft_query(context).where(TicketDraft.id == draft_id))
    if row is None:
        missing()
    revision = await db.scalar(
        select(DraftRevision).where(
            DraftRevision.organization_id == context.organization.id,
            DraftRevision.id == row.current_revision_id,
            DraftRevision.draft_id == row.id,
        )
    )
    return {
        "id": row.id,
        "status": row.status,
        "revision": None
        if revision is None
        else {
            "id": revision.id,
            "version": revision.revision_number,
            "title": revision.title,
            "description": revision.description,
            "category": revision.category,
            "impact": revision.impact,
            "priority": revision.priority,
            "expires_at": revision.expires_at,
            "attachments": [
                {k: a[k] for k in ("filename", "media_type", "size_bytes")}
                for a in revision.attachments
            ],
        },
    }
