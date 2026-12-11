"""Organization membership management and one-time, revocable invitation links."""

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.security import HTTPAuthorizationCredentials
from pwdlib import PasswordHash
from sqlalchemy import delete, exists, func, or_, select
from starlette.concurrency import run_in_threadpool

from app.api.access import AdminDep, SessionDep, bearer, token_digest
from app.api.routes.auth import limit_login
from app.models import (
    AuditEvent,
    AuthSession,
    MemberInvitation,
    Membership,
    MembershipRole,
    Organization,
    Ticket,
    User,
)
from app.schemas.members import AcceptInvitation, InvitationToken, InviteMember, UpdateMember
from app.services.tickets import require_role, transaction

router = APIRouter(prefix="/api/v1", tags=["members"])


def audit(db, context, action, resource, details):
    db.add(
        AuditEvent(
            organization_id=context.organization.id,
            actor_membership_id=context.membership.id,
            action=action,
            resource_type="membership",
            resource_id=resource,
            details=details,
        )
    )


async def member_view(db, member, user):
    roles = list(
        (
            await db.scalars(
                select(MembershipRole.role)
                .where(
                    MembershipRole.organization_id == member.organization_id,
                    MembershipRole.membership_id == member.id,
                )
                .order_by(MembershipRole.role)
            )
        ).all()
    )
    return {
        "id": member.id,
        "display_name": user.display_name,
        "email": user.email,
        "is_active": member.is_active and user.is_active,
        "membership_active": member.is_active,
        "user_is_active": user.is_active,
        "roles": roles,
        "version": member.version,
    }


@router.get("/members")
async def members(
    context: AdminDep,
    db: SessionDep,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    q: str = Query("", max_length=80),
):
    query = (
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.organization_id == context.organization.id)
    )
    if q.strip():
        query = query.where(
            or_(
                User.email.icontains(q.strip(), autoescape=True),
                User.display_name.icontains(q.strip(), autoescape=True),
            )
        )
    rows = (await db.execute(query.order_by(User.email).offset(offset).limit(limit))).all()
    return [await member_view(db, member, user) for member, user in rows]


@router.patch("/members/{member_id}")
async def update_member(
    member_id: uuid.UUID, body: UpdateMember, context: AdminDep, db: SessionDep
):
    try:
        return await _update_member(member_id, body, context, db)
    except HTTPException as exc:
        reasons = {
            "不能停用或移除本组织最后一名有效管理员": "last_admin",
            "该处理人员还有未关闭工单，请先完成转交或关闭": "open_tickets",
        }
        if exc.status_code == 409 and exc.detail in reasons:
            for entity in (
                context.organization,
                context.membership,
                context.identity.user,
                context.identity.session,
            ):
                await db.refresh(entity)
            async with transaction(db, context):
                audit(
                    db,
                    context,
                    "member.change_rejected",
                    member_id,
                    {"reason_code": reasons[exc.detail]},
                )
        raise


async def _update_member(member_id, body, context, db):
    async with transaction(db, context, exclusive=True):
        require_role(context, "admin")
        row = (
            await db.execute(
                select(Membership, User)
                .join(User, User.id == Membership.user_id)
                .where(
                    Membership.organization_id == context.organization.id,
                    Membership.id == member_id,
                )
                .with_for_update(of=Membership)
            )
        ).first()
        if row is None:
            raise HTTPException(404, "成员不存在或无权访问")
        member, user = row
        if member.version != body.expected_version:
            raise HTTPException(409, "成员已更新，请刷新后重试")
        before = await member_view(db, member, user)
        if body.is_active and not user.is_active:
            raise HTTPException(409, "该全局账号已停用，不能通过组织成员设置恢复")
        if (
            member.is_active
            and user.is_active
            and "admin" in before["roles"]
            and (not body.is_active or "admin" not in body.roles)
        ):
            remaining = await db.scalar(
                select(func.count())
                .select_from(Membership)
                .join(User, User.id == Membership.user_id)
                .where(
                    Membership.organization_id == context.organization.id,
                    Membership.id != member.id,
                    Membership.is_active.is_(True),
                    User.is_active.is_(True),
                    exists(
                        select(MembershipRole.id).where(
                            MembershipRole.organization_id == context.organization.id,
                            MembershipRole.membership_id == Membership.id,
                            MembershipRole.role == "admin",
                        )
                    ),
                )
            )
            if not remaining:
                raise HTTPException(409, "不能停用或移除本组织最后一名有效管理员")
        if not body.is_active or "handler" not in body.roles:
            pending = await db.scalar(
                select(Ticket.id)
                .where(
                    Ticket.organization_id == context.organization.id,
                    Ticket.assigned_to_membership_id == member.id,
                    Ticket.status != "closed",
                )
                .limit(1)
            )
            if pending:
                raise HTTPException(409, "该处理人员还有未关闭工单，请先完成转交或关闭")
        if before["roles"] == body.roles and member.is_active == body.is_active:
            raise HTTPException(409, "成员状态和角色未变化")
        await db.execute(
            delete(MembershipRole).where(
                MembershipRole.organization_id == context.organization.id,
                MembershipRole.membership_id == member.id,
            )
        )
        for role in body.roles:
            db.add(
                MembershipRole(
                    organization_id=context.organization.id, membership_id=member.id, role=role
                )
            )
        member.is_active = body.is_active
        member.version += 1
        audit(
            db,
            context,
            "member.updated",
            member.id,
            {
                "before": {"roles": before["roles"], "is_active": before["membership_active"]},
                "after": {"roles": body.roles, "is_active": body.is_active},
                "version": member.version,
            },
        )
        await db.flush()
        result = await member_view(db, member, user)
    return result


def invitation_view(row):
    state = (
        "accepted"
        if row.accepted_at
        else "revoked"
        if row.revoked_at
        else "expired"
        if row.expires_at <= datetime.now(UTC)
        else "pending"
    )
    return {
        "id": row.id,
        "email": row.email,
        "roles": row.roles,
        "expires_at": row.expires_at,
        "created_at": row.created_at,
        "status": state,
    }


@router.get("/member-invitations")
async def invitations(
    context: AdminDep,
    db: SessionDep,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    rows = (
        await db.scalars(
            select(MemberInvitation)
            .where(MemberInvitation.organization_id == context.organization.id)
            .order_by(MemberInvitation.created_at.desc(), MemberInvitation.id)
            .offset(offset)
            .limit(limit)
        )
    ).all()
    return [invitation_view(row) for row in rows]


@router.post("/member-invitations", status_code=201)
async def invite(body: InviteMember, context: AdminDep, db: SessionDep):
    async with transaction(db, context, exclusive=True):
        require_role(context, "admin")
        existing = await db.scalar(
            select(Membership.id)
            .join(User, User.id == Membership.user_id)
            .where(Membership.organization_id == context.organization.id, User.email == body.email)
        )
        if existing:
            raise HTTPException(409, "该邮箱已是本组织成员，请直接编辑成员")
        pending = await db.scalar(
            select(MemberInvitation.id).where(
                MemberInvitation.organization_id == context.organization.id,
                MemberInvitation.email == body.email,
                MemberInvitation.accepted_at.is_(None),
                MemberInvitation.revoked_at.is_(None),
                MemberInvitation.expires_at > datetime.now(UTC),
            )
        )
        if pending:
            raise HTTPException(409, "该邮箱已有有效邀请，可先撤销再重新创建")
        token = secrets.token_urlsafe(48)
        row = MemberInvitation(
            organization_id=context.organization.id,
            invited_by_membership_id=context.membership.id,
            email=body.email,
            roles=body.roles,
            token_hash=token_digest(token),
            expires_at=datetime.now(UTC) + timedelta(hours=48),
        )
        db.add(row)
        await db.flush()
        audit(db, context, "member.invited", row.id, {"roles": body.roles})
    return {**invitation_view(row), "token": token}


@router.post("/member-invitations/{invitation_id}/revoke", status_code=204)
async def revoke(invitation_id: uuid.UUID, context: AdminDep, db: SessionDep):
    async with transaction(db, context, exclusive=True):
        require_role(context, "admin")
        row = await db.scalar(
            select(MemberInvitation)
            .where(
                MemberInvitation.organization_id == context.organization.id,
                MemberInvitation.id == invitation_id,
            )
            .with_for_update()
        )
        if row is None:
            raise HTTPException(404, "邀请不存在或无权访问")
        if row.accepted_at:
            raise HTTPException(409, "邀请已接受，请通过成员管理调整权限")
        row.revoked_at = datetime.now(UTC)
        audit(db, context, "member.invitation_revoked", row.id, {})


async def valid_invite(db, token):
    row = (
        await db.execute(
            select(MemberInvitation, Organization)
            .join(Organization, Organization.id == MemberInvitation.organization_id)
            .where(
                MemberInvitation.token_hash == token_digest(token), Organization.is_active.is_(True)
            )
        )
    ).first()
    if (
        row is None
        or row[0].revoked_at
        or row[0].accepted_at
        or row[0].expires_at <= datetime.now(UTC)
    ):
        raise HTTPException(404, "邀请不存在、已使用或已失效")
    return row


@router.post("/invitations/inspect")
async def inspect_invitation(body: InvitationToken, request: Request, db: SessionDep):
    limit_login(request)
    invitation, org = await valid_invite(db, body.token)
    existing = await db.scalar(select(User.id).where(User.email == invitation.email))
    return {
        "email": invitation.email,
        "organization_name": org.name,
        "roles": invitation.roles,
        "expires_at": invitation.expires_at,
        "existing_account": bool(existing),
    }


@router.post("/invitations/accept")
async def accept(
    body: AcceptInvitation,
    request: Request,
    db: SessionDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
):
    limit_login(request)
    async with transaction(db):
        invitation, org = await valid_invite(db, body.token)
        # Same exclusive organization lock as member changes and invitation revocation.
        await db.scalar(select(Organization.id).where(Organization.id == org.id).with_for_update())
        await db.refresh(invitation, with_for_update=True)
        invitation, org = await valid_invite(db, body.token)
        user = await db.scalar(select(User).where(User.email == invitation.email))
        if user is not None:
            authorized = await db.scalar(
                select(AuthSession).where(
                    AuthSession.token_hash == token_digest(credentials.credentials)
                    if credentials
                    else False,
                    AuthSession.user_id == user.id,
                    AuthSession.revoked_at.is_(None),
                    AuthSession.expires_at > datetime.now(UTC),
                )
            )
            if authorized is None or not user.is_active:
                raise HTTPException(403, "请先使用受邀邮箱的有效账号登录，再接受邀请")
            authorized.revoked_at = datetime.now(UTC)
        else:
            if body.display_name is None or body.password is None:
                raise HTTPException(422, "新用户需要填写姓名和至少 10 位密码")
            encoded = await run_in_threadpool(
                PasswordHash.recommended().hash, body.password.get_secret_value()
            )
            user = User(
                email=invitation.email, display_name=body.display_name, password_hash=encoded
            )
            db.add(user)
            await db.flush()
        member = await db.scalar(
            select(Membership).where(
                Membership.organization_id == org.id, Membership.user_id == user.id
            )
        )
        if member is not None:
            raise HTTPException(409, "你已经是本组织成员，请联系管理员调整权限")
        member = Membership(organization_id=org.id, user_id=user.id)
        db.add(member)
        await db.flush()
        for role in invitation.roles:
            db.add(MembershipRole(organization_id=org.id, membership_id=member.id, role=role))
        invitation.accepted_at = datetime.now(UTC)
        invitation.accepted_by_user_id = user.id
        db.add(
            AuditEvent(
                organization_id=org.id,
                actor_membership_id=member.id,
                action="member.joined",
                resource_type="membership",
                resource_id=member.id,
                details={"invitation_id": str(invitation.id), "roles": invitation.roles},
            )
        )
        token = secrets.token_urlsafe(48)
        db.add(
            AuthSession(
                user_id=user.id,
                token_hash=token_digest(token),
                selected_organization_id=org.id,
                expires_at=datetime.now(UTC)
                + timedelta(hours=request.app.state.settings.session_hours),
            )
        )
    return {"access_token": token, "token_type": "bearer"}
