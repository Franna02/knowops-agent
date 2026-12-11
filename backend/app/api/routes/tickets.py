"""Authorized ticket queries and explicit workflow commands."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Response
from sqlalchemy import exists, func, or_, select

from app.api.access import NOT_FOUND, AdminDep, ContextDep, SessionDep, ticket_scope
from app.models import Membership, MembershipRole, Ticket, TicketComment, TicketEvent, User
from app.schemas.tickets import (
    AddComment,
    AssignTicket,
    Category,
    CommentResult,
    CommentView,
    EventView,
    ReopenTicket,
    ResolveTicket,
    TicketCreate,
    TicketStatus,
    TicketView,
    UpdateClassification,
    VersionCommand,
)
from app.services import tickets as service

router = APIRouter(
    prefix="/api/v1",
    tags=["tickets"],
    responses={
        401: {"description": "未登录或会话已失效"},
        403: {"description": "当前角色无权执行此操作"},
        404: {"description": "资源不存在或无权访问"},
        409: {"description": "版本、状态或提交标识冲突，或尚未选择组织"},
        503: {"description": "写入期间数据库暂不可用"},
    },
)


def scoped(context, scope):
    conditions = list(ticket_scope(context))
    if scope == "mine":
        conditions.append(Ticket.submitted_by_membership_id == context.membership.id)
    elif scope == "assigned":
        if "handler" not in context.roles:
            raise HTTPException(403, "当前角色没有指派工单工作台")
        conditions.append(Ticket.assigned_to_membership_id == context.membership.id)
    return conditions


@router.get("/tickets/summary", summary="统计当前工单范围的真实状态数量")
async def summary(
    context: ContextDep, db: SessionDep, scope: Literal["mine", "assigned", "visible"] = "visible"
):
    rows = await db.execute(
        select(Ticket.status, func.count()).where(*scoped(context, scope)).group_by(Ticket.status)
    )
    counts = dict(rows.all())
    return {
        "total": sum(counts.values()),
        **{
            status: counts.get(status, 0)
            for status in ("pending", "in_progress", "resolved", "closed")
        },
    }


@router.post(
    "/tickets",
    response_model=TicketView,
    status_code=201,
    summary="确认普通表单并创建工单",
    responses={200: {"model": TicketView, "description": "相同提交的重试，返回原工单当前状态"}},
)
async def create_ticket(
    body: TicketCreate, response: Response, context: ContextDep, db: SessionDep
):
    ticket, created = await service.create_ticket(db, context, body)
    response.status_code = 201 if created else 200
    response.headers["Location"] = f"/api/v1/tickets/{ticket.id}"
    response.headers["Idempotency-Replayed"] = "false" if created else "true"
    return ticket


@router.get("/tickets", response_model=list[TicketView], summary="搜索和分页查询权限范围内的工单")
async def tickets(
    context: ContextDep,
    db: SessionDep,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    status: TicketStatus | None = None,
    category: Category | None = None,
    q: str | None = Query(None, min_length=1, max_length=80),
    scope: Literal["mine", "assigned", "visible"] = "visible",
):
    query = select(Ticket).where(*scoped(context, scope))
    if status:
        query = query.where(Ticket.status == status)
    if category:
        query = query.where(Ticket.category == category)
    if q:
        query = query.where(
            or_(
                Ticket.title.icontains(q, autoescape=True),
                Ticket.ticket_number.icontains(q, autoescape=True),
            )
        )
    return (
        await db.scalars(
            query.order_by(Ticket.created_at.desc(), Ticket.id).offset(offset).limit(limit)
        )
    ).all()


@router.get(
    "/tickets/submissions/{submission_key}",
    response_model=TicketView,
    summary="按本人提交标识找回工单",
)
async def submission_result(submission_key: UUID, context: ContextDep, db: SessionDep):
    ticket = await db.scalar(
        select(Ticket).where(
            Ticket.organization_id == context.organization.id,
            Ticket.submitted_by_membership_id == context.membership.id,
            Ticket.submission_key == submission_key,
        )
    )
    if ticket is None:
        raise HTTPException(404, NOT_FOUND)
    return ticket


@router.get("/ticket-handlers", summary="管理员查询有效处理人员候选")
async def ticket_handlers(context: AdminDep, db: SessionDep):
    rows = (
        await db.execute(
            select(Membership.id, User.display_name)
            .join(User, User.id == Membership.user_id)
            .where(
                Membership.organization_id == context.organization.id,
                Membership.is_active.is_(True),
                User.is_active.is_(True),
                exists(
                    select(MembershipRole.id).where(
                        MembershipRole.organization_id == context.organization.id,
                        MembershipRole.membership_id == Membership.id,
                        MembershipRole.role == "handler",
                    )
                ),
            )
            .order_by(User.display_name, Membership.id)
            .limit(100)
        )
    ).all()
    return [{"membership_id": mid, "display_name": name} for mid, name in rows]


@router.get("/tickets/{ticket_id}", response_model=TicketView, summary="查看工单详情与最新版本")
async def ticket_detail(ticket_id: UUID, context: ContextDep, db: SessionDep):
    return await service.get_ticket(db, context, ticket_id)


@router.get("/tickets/{ticket_id}/participants", summary="读取本工单涉及人员的显示名称")
async def participants(ticket_id: UUID, context: ContextDep, db: SessionDep):
    ticket = await service.get_ticket(db, context, ticket_id)
    references = (
        select(TicketComment.author_membership_id)
        .where(
            TicketComment.organization_id == context.organization.id,
            TicketComment.ticket_id == ticket_id,
        )
        .union(
            select(TicketEvent.actor_membership_id).where(
                TicketEvent.organization_id == context.organization.id,
                TicketEvent.ticket_id == ticket_id,
            )
        )
    )
    rows = await db.execute(
        select(Membership.id, User.display_name)
        .join(User, User.id == Membership.user_id)
        .where(
            Membership.organization_id == context.organization.id,
            or_(
                Membership.id.in_(references),
                Membership.id == ticket.submitted_by_membership_id,
                Membership.id == ticket.assigned_to_membership_id,
            ),
        )
    )
    return [{"membership_id": mid, "display_name": name} for mid, name in rows]


@router.post(
    "/tickets/{ticket_id}/assign", response_model=TicketView, summary="管理员分配或重新分配处理人"
)
async def assign(ticket_id: UUID, body: AssignTicket, context: ContextDep, db: SessionDep):
    return await service.assign_ticket(db, context, ticket_id, body)


@router.post(
    "/tickets/{ticket_id}/start", response_model=TicketView, summary="被指派人员或管理员开始处理"
)
async def start(ticket_id: UUID, body: VersionCommand, context: ContextDep, db: SessionDep):
    return await service.transition_ticket(db, context, ticket_id, body, "start")


@router.post(
    "/tickets/{ticket_id}/resolve", response_model=TicketView, summary="提交处理结果并标记已解决"
)
async def resolve(ticket_id: UUID, body: ResolveTicket, context: ContextDep, db: SessionDep):
    return await service.transition_ticket(db, context, ticket_id, body, "resolve")


@router.post(
    "/tickets/{ticket_id}/close", response_model=TicketView, summary="提交人确认关闭已解决工单"
)
async def close(ticket_id: UUID, body: VersionCommand, context: ContextDep, db: SessionDep):
    return await service.transition_ticket(db, context, ticket_id, body, "close")


@router.post(
    "/tickets/{ticket_id}/reopen",
    response_model=TicketView,
    summary="提交人反馈仍未解决，返回处理中",
)
async def reopen(ticket_id: UUID, body: ReopenTicket, context: ContextDep, db: SessionDep):
    return await service.transition_ticket(db, context, ticket_id, body, "reopen")


@router.patch(
    "/tickets/{ticket_id}/classification", response_model=TicketView, summary="修改类别或优先级"
)
async def classification(
    ticket_id: UUID, body: UpdateClassification, context: ContextDep, db: SessionDep
):
    return await service.update_classification(db, context, ticket_id, body)


@router.post(
    "/tickets/{ticket_id}/comments",
    response_model=CommentResult,
    status_code=201,
    summary="追加回复并返回最新工单版本",
)
async def add_comment(ticket_id: UUID, body: AddComment, context: ContextDep, db: SessionDep):
    ticket, comment = await service.comment_on_ticket(db, context, ticket_id, body)
    return CommentResult(
        ticket=TicketView.model_validate(ticket), comment=CommentView.model_validate(comment)
    )


@router.get(
    "/tickets/{ticket_id}/comments", response_model=list[CommentView], summary="分页读取回复"
)
async def comments(
    ticket_id: UUID,
    context: ContextDep,
    db: SessionDep,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    await service.get_ticket(db, context, ticket_id)
    return (
        await db.scalars(
            select(TicketComment)
            .where(
                TicketComment.organization_id == context.organization.id,
                TicketComment.ticket_id == ticket_id,
            )
            .order_by(TicketComment.created_at, TicketComment.id)
            .offset(offset)
            .limit(limit)
        )
    ).all()


@router.get(
    "/tickets/{ticket_id}/events", response_model=list[EventView], summary="分页读取工单处理时间线"
)
async def events(
    ticket_id: UUID,
    context: ContextDep,
    db: SessionDep,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    await service.get_ticket(db, context, ticket_id)
    rows = (
        await db.scalars(
            select(TicketEvent)
            .where(
                TicketEvent.organization_id == context.organization.id,
                TicketEvent.ticket_id == ticket_id,
            )
            .order_by(TicketEvent.created_at, TicketEvent.id)
            .offset(offset)
            .limit(limit)
        )
    ).all()
    return [
        EventView(
            id=row.id,
            actor_membership_id=row.actor_membership_id,
            event_type=row.event_type,
            details={
                key: value for key, value in row.details.items() if key != "submission_fingerprint"
            },
            created_at=row.created_at,
        )
        for row in rows
    ]
