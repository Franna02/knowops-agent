import secrets
import time
from collections import OrderedDict
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, HTTPException, Request, Response
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from app.api.access import ContextDep, IdentityDep, SessionDep, membership_context, token_digest
from app.models import AuthSession, Membership, Organization, User
from app.schemas.auth import LoginRequest, SelectOrganizationRequest, TokenResponse

router = APIRouter(prefix="/api/v1", tags=["authentication"])
hasher = PasswordHash.recommended()
dummy_hash = hasher.hash("not-a-real-account-password")


def limit_login(request: Request):
    # A bounded, local development limiter; distributed deployment needs a shared store.
    attempts = getattr(request.app.state, "login_attempts", None)
    if attempts is None:
        attempts = request.app.state.login_attempts = OrderedDict()
    key = request.client.host if request.client else "unknown"
    now = time.monotonic()
    history = [t for t in attempts.pop(key, []) if now - t < 60]
    attempts[key] = (history + [now])[-10:]
    if len(attempts) > 4096:
        attempts.popitem(last=False)
    if len(history) >= 10:
        raise HTTPException(429, "登录尝试过于频繁，请稍后重试", headers={"Retry-After": "60"})


@router.post("/auth/login", response_model=TokenResponse)
async def login(body: LoginRequest, request: Request, response: Response, db: SessionDep):
    limit_login(request)
    user = await db.scalar(select(User).where(User.email == body.email.strip().lower()))
    encoded = user.password_hash if user is not None else dummy_hash
    try:
        verified = await run_in_threadpool(hasher.verify, body.password.get_secret_value(), encoded)
    except (ValueError, UnknownHashError):
        verified = False
    if not verified or user is None or not user.is_active:
        raise HTTPException(401, "邮箱或密码错误", headers={"WWW-Authenticate": "Bearer"})
    # Recheck after the slow password verification so a concurrent disable is observed.
    await db.refresh(user, with_for_update={"read": True})
    if not user.is_active or user.password_hash != encoded:
        raise HTTPException(401, "邮箱或密码错误")
    token = secrets.token_urlsafe(48)
    expiry = datetime.now(UTC) + timedelta(hours=request.app.state.settings.session_hours)
    db.add(AuthSession(user_id=user.id, token_hash=token_digest(token), expires_at=expiry))
    await db.commit()
    response.headers["Cache-Control"] = "no-store"
    return TokenResponse(access_token=token, expires_at=expiry)


@router.get("/auth/me")
async def me(identity: IdentityDep):
    return {
        "id": identity.user.id,
        "email": identity.user.email,
        "display_name": identity.user.display_name,
        "selected_organization_id": identity.session.selected_organization_id,
    }


@router.get("/organizations")
async def organizations(identity: IdentityDep, db: SessionDep):
    rows = (
        await db.execute(
            select(Organization, Membership)
            .join(Membership, Membership.organization_id == Organization.id)
            .where(
                Membership.user_id == identity.user.id,
                Membership.is_active.is_(True),
                Organization.is_active.is_(True),
            )
            .order_by(Organization.slug)
        )
    ).all()
    return [{"id": o.id, "name": o.name, "slug": o.slug, "membership_id": m.id} for o, m in rows]


@router.get("/auth/context", summary="读取当前组织的有效成员身份与实时角色")
async def current_context(context: ContextDep):
    return {
        "organization_id": context.organization.id,
        "membership_id": context.membership.id,
        "roles": sorted(context.roles),
    }


@router.post("/auth/select-organization")
async def select_organization(
    body: SelectOrganizationRequest, identity: IdentityDep, db: SessionDep
):
    context = await membership_context(db, identity, body.organization_id)
    identity.session.selected_organization_id = context.organization.id
    await db.commit()
    return {
        "organization_id": context.organization.id,
        "membership_id": context.membership.id,
        "roles": sorted(context.roles),
    }


@router.post("/auth/logout", status_code=204)
async def logout(identity: IdentityDep, db: SessionDep):
    identity.session.revoked_at = datetime.now(UTC)
    await db.commit()
    return Response(status_code=204, headers={"Cache-Control": "no-store"})
