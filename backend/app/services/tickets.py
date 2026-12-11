"""Ticket transactions, authorization, optimistic versions and immutable history."""

import hashlib
import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import StaleDataError

from app.api.access import NOT_FOUND, OrganizationContext, membership_context, ticket_scope
from app.models import (
    AuditEvent,
    AuthSession,
    Membership,
    MembershipRole,
    Organization,
    Ticket,
    TicketAttachment,
    TicketComment,
    TicketEvent,
    User,
)
from app.schemas.tickets import (
    AddComment,
    AssignTicket,
    ReopenTicket,
    ResolveTicket,
    TicketCreate,
    UpdateClassification,
    VersionCommand,
)
from app.services.files import claimed_manifest

VERSION_CONFLICT = "工单已更新，请检查后重试"


@asynccontextmanager
async def transaction(db: AsyncSession, context=None, *, exclusive=False):
    # Authentication has already started the request's transaction. Commit everything together.
    try:
        if context is not None:
            # Member changes take the exclusive organization lock. Ticket writes take a
            # shared lock before any ticket/member lock, then recheck current authority.
            org = await db.scalar(
                select(Organization.id)
                .where(Organization.id == context.organization.id, Organization.is_active.is_(True))
                .with_for_update(read=not exclusive)
            )
            valid = await db.scalar(
                select(AuthSession.id)
                .join(User, User.id == AuthSession.user_id)
                .where(
                    AuthSession.id == context.identity.session.id,
                    AuthSession.selected_organization_id == context.organization.id,
                    AuthSession.revoked_at.is_(None),
                    AuthSession.expires_at > datetime.now(UTC),
                    User.is_active.is_(True),
                )
            )
            if not org or not valid:
                raise HTTPException(401, "登录或组织身份已失效，请重新登录")
            fresh = await membership_context(db, context.identity, context.organization.id)
            context.roles = fresh.roles
        yield
        await db.commit()
    except (IntegrityError, StaleDataError) as error:
        await db.rollback()
        raise HTTPException(409, "数据状态已变化，请刷新后重试") from error
    except DBAPIError as error:
        await db.rollback()
        if getattr(error.orig, "sqlstate", None) in {"40001", "40P01", "55P03", "57014"}:
            raise HTTPException(409, "资源正在被更新，请稍后刷新重试") from error
        raise HTTPException(503, "数据库暂不可用，请稍后重试") from error
    except Exception:
        await db.rollback()
        raise


def require_role(context: OrganizationContext, *roles: str):
    if not context.roles.intersection(roles):
        raise HTTPException(403, "当前角色无权执行此操作")


async def get_ticket(db, context, ticket_id: UUID, *, lock=False) -> Ticket:
    query = select(Ticket).where(*ticket_scope(context), Ticket.id == ticket_id)
    if lock:
        query = query.with_for_update()
    row = await db.scalar(query)
    if row is None:
        raise HTTPException(404, NOT_FOUND)
    return row


def check_version(ticket: Ticket, expected: int):
    if ticket.version != expected:
        raise HTTPException(409, VERSION_CONFLICT)


def check_state(ticket: Ticket, *states: str):
    if ticket.status not in states:
        raise HTTPException(409, "当前工单状态不允许此操作")


def require_processor(ticket: Ticket, context: OrganizationContext):
    if "admin" not in context.roles and not (
        "handler" in context.roles and ticket.assigned_to_membership_id == context.membership.id
    ):
        raise HTTPException(403, "仅被指派处理人员或组织管理员可执行此操作")


def require_submitter(ticket: Ticket, context: OrganizationContext):
    if ticket.submitted_by_membership_id != context.membership.id:
        raise HTTPException(403, "仅工单提交人可确认关闭或反馈未解决")


async def record(db, context, ticket, event_type, details):
    # Save business history and audit summary in the same transaction as the command.
    summary = {"version": ticket.version, "status": ticket.status, **details}
    db.add(
        TicketEvent(
            organization_id=context.organization.id,
            ticket_id=ticket.id,
            actor_membership_id=context.membership.id,
            event_type=event_type,
            details=summary,
        )
    )
    db.add(
        AuditEvent(
            organization_id=context.organization.id,
            actor_membership_id=context.membership.id,
            action="ticket." + event_type,
            resource_type="ticket",
            resource_id=ticket.id,
            # Avoid copying question, reply, result or reason into general audit summaries.
            details={"version": ticket.version, "status": ticket.status},
        )
    )
    await db.flush()


def payload_fingerprint(body: TicketCreate) -> str:
    fields = body.model_dump(mode="json", exclude={"submission_key"})
    if not fields.get("attachment_ids"):
        fields.pop("attachment_ids", None)
    canonical = json.dumps(fields, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


async def create_ticket(db, context, body: TicketCreate) -> tuple[Ticket, bool]:
    fingerprint = payload_fingerprint(body)
    async with transaction(db, context):

        async def lookup():
            return await db.scalar(
                select(Ticket).where(
                    Ticket.organization_id == context.organization.id,
                    Ticket.submitted_by_membership_id == context.membership.id,
                    Ticket.submission_key == body.submission_key,
                )
            )

        async def replay(ticket):
            original = await db.scalar(
                select(TicketEvent.details).where(
                    TicketEvent.organization_id == context.organization.id,
                    TicketEvent.ticket_id == ticket.id,
                    TicketEvent.event_type == "created",
                )
            )
            if not original or original.get("submission_fingerprint") != fingerprint:
                raise HTTPException(409, "提交标识已用于其他内容，请为新表单生成新的提交标识")
            return ticket, False

        previous = await lookup()
        if previous is not None:
            return await replay(previous)
        uploads, manifest = await claimed_manifest(db, context, body.attachment_ids)
        # A second duplicate may have waited on the upload locks. Recheck after waiting.
        previous = await lookup()
        if previous is not None:
            return await replay(previous)
        if any(row.ticket_id is not None for row in uploads):
            raise HTTPException(409, "附件已用于其他工单")
        if any(row.expires_at <= datetime.now(UTC) for row in uploads):
            raise HTTPException(409, "暂存附件已过期，请移除后重新上传")
        # The unique key serializes concurrent submissions; no check-then-insert race.
        inserted = await db.scalar(
            insert(Ticket)
            .values(
                organization_id=context.organization.id,
                submitted_by_membership_id=context.membership.id,
                **body.model_dump(exclude={"attachment_ids"}),
                attachments=manifest,
                source="form",
                status="pending",
                version=1,
            )
            .on_conflict_do_nothing(
                index_elements=["organization_id", "submitted_by_membership_id", "submission_key"]
            )
            .returning(Ticket.id)
        )
        ticket = await db.scalar(
            select(Ticket).where(
                Ticket.organization_id == context.organization.id,
                Ticket.submitted_by_membership_id == context.membership.id,
                Ticket.submission_key == body.submission_key,
            )
        )
        if inserted is None:
            return await replay(ticket)
        for ordinal, (upload, metadata) in enumerate(zip(uploads, manifest, strict=True), 1):
            upload.ticket_id = ticket.id
            db.add(
                TicketAttachment(
                    organization_id=context.organization.id,
                    ticket_id=ticket.id,
                    ordinal=ordinal,
                    **metadata,
                )
            )
        await record(
            db,
            context,
            ticket,
            "created",
            {"source": "form", "submission_fingerprint": fingerprint},
        )
    return ticket, True


async def active_handler(db, context, membership_id: UUID):
    # Lock the target member and user until assignment commits; a concurrent disable waits.
    member = await db.scalar(
        select(Membership)
        .where(
            Membership.id == membership_id,
            Membership.organization_id == context.organization.id,
            Membership.is_active.is_(True),
        )
        .with_for_update(read=True)
    )
    if member is not None:
        user = await db.scalar(
            select(User)
            .where(User.id == member.user_id, User.is_active.is_(True))
            .with_for_update(read=True)
        )
        role = await db.scalar(
            select(MembershipRole)
            .where(
                MembershipRole.organization_id == context.organization.id,
                MembershipRole.membership_id == membership_id,
                MembershipRole.role == "handler",
            )
            .with_for_update(read=True)
        )
        if user is not None and role is not None:
            return
    raise HTTPException(404, "处理人员不存在或不可分配")


async def assign_ticket(db, context, ticket_id, body: AssignTicket):
    async with transaction(db, context):
        require_role(context, "admin")
        ticket = await get_ticket(db, context, ticket_id, lock=True)
        check_version(ticket, body.expected_version)
        check_state(ticket, "pending", "in_progress")
        old_assignee = ticket.assigned_to_membership_id
        if old_assignee == body.assigned_to_membership_id:
            raise HTTPException(409, "处理人员未变化")
        if old_assignee is not None and body.reason is None:
            raise HTTPException(422, "重新分配必须填写 5 至 500 字原因")
        await active_handler(db, context, body.assigned_to_membership_id)
        ticket.assigned_to_membership_id = body.assigned_to_membership_id
        await db.flush()
        await record(
            db,
            context,
            ticket,
            "assigned" if old_assignee is None else "reassigned",
            {
                "previous_assignee_id": str(old_assignee) if old_assignee else None,
                "assigned_to_membership_id": str(body.assigned_to_membership_id),
                "reason": body.reason,
            },
        )
    return ticket


async def transition_ticket(db, context, ticket_id, body: VersionCommand, action: str):
    async with transaction(db, context):
        ticket = await get_ticket(db, context, ticket_id, lock=True)
        if action in {"start", "resolve"}:
            require_processor(ticket, context)
        else:
            require_submitter(ticket, context)
        check_version(ticket, body.expected_version)
        before = ticket.status
        details = {"from_status": before}
        if action == "start":
            check_state(ticket, "pending")
            if ticket.assigned_to_membership_id is None:
                raise HTTPException(409, "请先分配有效处理人员")
            ticket.status = "in_progress"
        elif action == "resolve":
            assert isinstance(body, ResolveTicket)
            check_state(ticket, "in_progress")
            ticket.status = "resolved"
            ticket.resolution = body.resolution
            ticket.resolved_at = datetime.now(UTC)
            details["resolution"] = body.resolution
        elif action == "close":
            check_state(ticket, "resolved")
            ticket.status = "closed"
            ticket.closed_at = datetime.now(UTC)
        elif action == "reopen":
            assert isinstance(body, ReopenTicket)
            check_state(ticket, "resolved")
            ticket.status = "in_progress"
            ticket.reopen_reason = body.reason
            ticket.resolved_at = None
            details["reason"] = body.reason
        else:
            raise ValueError("Unknown ticket transition")
        await db.flush()
        # Database triggers set the authoritative timestamps.
        await db.refresh(ticket)
        await record(db, context, ticket, action, {**details, "to_status": ticket.status})
    return ticket


async def comment_on_ticket(db, context, ticket_id, body: AddComment):
    async with transaction(db, context):
        ticket = await get_ticket(db, context, ticket_id, lock=True)
        check_version(ticket, body.expected_version)
        check_state(ticket, "pending", "in_progress", "resolved")
        ticket.version += 1
        await db.flush()
        comment = TicketComment(
            organization_id=context.organization.id,
            ticket_id=ticket.id,
            author_membership_id=context.membership.id,
            content=body.content,
        )
        db.add(comment)
        await db.flush()
        await record(db, context, ticket, "commented", {"comment_id": str(comment.id)})
    return ticket, comment


async def update_classification(db, context, ticket_id, body: UpdateClassification):
    async with transaction(db, context):
        ticket = await get_ticket(db, context, ticket_id, lock=True)
        require_processor(ticket, context)
        check_version(ticket, body.expected_version)
        check_state(ticket, "pending", "in_progress", "resolved")
        if "admin" not in context.roles:
            check_state(ticket, "in_progress")
        changes = {
            key: value
            for key, value in body.model_dump(
                exclude={"expected_version"}, exclude_none=True
            ).items()
            if getattr(ticket, key) != value
        }
        if not changes:
            raise HTTPException(409, "类别和优先级未变化")
        before = {key: getattr(ticket, key) for key in changes}
        for key, value in changes.items():
            setattr(ticket, key, value)
        await db.flush()
        await record(db, context, ticket, "classified", {"before": before, "after": changes})
    return ticket
