"""Shared server-side identity, selected organization and resource policies."""

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.models import (
    AuthSession,
    KnowledgeBase,
    KnowledgeBaseRoleGrant,
    Membership,
    MembershipRole,
    Organization,
    Ticket,
    User,
)

SessionDep = Annotated[AsyncSession, Depends(get_session)]
bearer = HTTPBearer(auto_error=False)
NOT_FOUND = "资源不存在或无权访问"


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass
class Identity:
    user: User
    session: AuthSession


@dataclass
class OrganizationContext:
    identity: Identity
    organization: Organization
    membership: Membership
    roles: frozenset[str]


async def current_identity(
    request: Request,
    response: Response,
    db: SessionDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Identity:
    response.headers["Cache-Control"] = "no-store"
    if credentials is not None and 20 <= len(credentials.credentials) <= 512:
        row = (
            await db.execute(
                select(AuthSession, User)
                .join(User, User.id == AuthSession.user_id)
                .where(
                    AuthSession.token_hash == token_digest(credentials.credentials),
                    AuthSession.revoked_at.is_(None),
                    AuthSession.expires_at > datetime.now(UTC),
                    User.is_active.is_(True),
                )
            )
        ).first()
        if row is not None:
            return Identity(user=row[1], session=row[0])
    raise HTTPException(
        401,
        "登录已失效，请重新登录",
        headers={"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"},
    )


IdentityDep = Annotated[Identity, Depends(current_identity)]


async def membership_context(
    db: AsyncSession, identity: Identity, organization_id
) -> OrganizationContext:
    row = (
        await db.execute(
            select(Membership, Organization)
            .join(Organization, Organization.id == Membership.organization_id)
            .where(
                Membership.user_id == identity.user.id,
                Membership.organization_id == organization_id,
                Membership.is_active.is_(True),
                Organization.is_active.is_(True),
            )
        )
    ).first()
    if row is None:
        raise HTTPException(404, NOT_FOUND)
    roles = frozenset(
        (
            await db.scalars(
                select(MembershipRole.role).where(
                    MembershipRole.organization_id == organization_id,
                    MembershipRole.membership_id == row[0].id,
                )
            )
        ).all()
    )
    if not roles:
        raise HTTPException(403, "当前成员没有可用角色")
    return OrganizationContext(identity, row[1], row[0], roles)


async def current_organization(identity: IdentityDep, db: SessionDep) -> OrganizationContext:
    if identity.session.selected_organization_id is None:
        raise HTTPException(409, "请先选择组织")
    return await membership_context(db, identity, identity.session.selected_organization_id)


ContextDep = Annotated[OrganizationContext, Depends(current_organization)]


def require_admin(context: ContextDep) -> OrganizationContext:
    if "admin" not in context.roles:
        raise HTTPException(403, "此操作需要组织管理员角色")
    return context


AdminDep = Annotated[OrganizationContext, Depends(require_admin)]


def ticket_scope(context: OrganizationContext):
    ownership = Ticket.submitted_by_membership_id == context.membership.id
    if "handler" in context.roles:
        ownership = or_(ownership, Ticket.assigned_to_membership_id == context.membership.id)
    if "admin" in context.roles:
        ownership = True
    return (Ticket.organization_id == context.organization.id, ownership)


def knowledge_scope(context: OrganizationContext):
    granted = exists(
        select(KnowledgeBaseRoleGrant.id).where(
            KnowledgeBaseRoleGrant.organization_id == context.organization.id,
            KnowledgeBaseRoleGrant.knowledge_base_id == KnowledgeBase.id,
            KnowledgeBaseRoleGrant.role.in_(context.roles),
        )
    )
    return (
        KnowledgeBase.organization_id == context.organization.id,
        True if "admin" in context.roles else granted,
    )
