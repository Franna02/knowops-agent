"""Insert stable local demonstration records without overwriting existing rows."""

import asyncio
import secrets
import sys
import uuid
from pathlib import Path

from dotenv import dotenv_values
from pwdlib import PasswordHash
from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import create_async_engine

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import PROJECT_ROOT  # noqa: E402
from app.db.migration_config import MigrationSettings  # noqa: E402
from app.models import (
    DraftRevision,
    KnowledgeBase,
    KnowledgeBaseRoleGrant,
    Membership,
    MembershipRole,
    Organization,
    Ticket,
    TicketDraft,
    TicketEvent,
    User,
)  # noqa: E402


def demo_id(label):
    return uuid.uuid5(uuid.NAMESPACE_URL, "knowops-demo-v1/" + label)


async def seed(connection, password):
    password_hash = PasswordHash.recommended().hash(password)

    async def ensure(model, label, **fields):
        result = await connection.execute(
            insert(model)
            .values(id=demo_id(label), **fields)
            .on_conflict_do_nothing(index_elements=["id"])
            .returning(model.id)
        )
        return result.scalar_one_or_none() is not None

    for org, name in (("a", "演示企业 A"), ("b", "演示企业 B")):
        await ensure(Organization, "org-" + org, slug="demo-" + org, name=name)
    people = [
        ("wang", "王同学", "a", "employee"),
        ("chen", "陈同学", "a", "employee"),
        ("li", "李工", "a", "handler"),
        ("zhou", "周工", "a", "handler"),
        ("zhao", "赵管理员", "a", "admin"),
        ("sun", "孙同学", "b", "employee"),
        ("zheng", "郑管理员", "b", "admin"),
    ]
    for key, name, org, role in people:
        await ensure(
            User,
            "user-" + key,
            email=key + "@knowops.example",
            display_name=name,
            password_hash=password_hash,
        )
        await ensure(
            Membership,
            "member-" + key,
            organization_id=demo_id("org-" + org),
            user_id=demo_id("user-" + key),
        )
        await ensure(
            MembershipRole,
            "role-" + key,
            organization_id=demo_id("org-" + org),
            membership_id=demo_id("member-" + key),
            role=role,
        )
    # The same person can have different roles in different organizations.
    await ensure(
        Membership, "member-wang-b", organization_id=demo_id("org-b"), user_id=demo_id("user-wang")
    )
    await ensure(
        MembershipRole,
        "role-wang-b",
        organization_id=demo_id("org-b"),
        membership_id=demo_id("member-wang-b"),
        role="handler",
    )
    await ensure(
        MembershipRole,
        "role-li-employee",
        organization_id=demo_id("org-a"),
        membership_id=demo_id("member-li"),
        role="employee",
    )
    for key, org, owner in (
        ("a-it", "a", "zhao"),
        ("a-private", "a", "zhao"),
        ("b-it", "b", "zheng"),
    ):
        await ensure(
            KnowledgeBase,
            "kb-" + key,
            organization_id=demo_id("org-" + org),
            slug=key,
            name=key + " 帮助中心",
            created_by_membership_id=demo_id("member-" + owner),
        )
        if key != "a-private":
            for role in ("employee", "handler"):
                await ensure(
                    KnowledgeBaseRoleGrant,
                    "kb-grant-" + key + role,
                    organization_id=demo_id("org-" + org),
                    knowledge_base_id=demo_id("kb-" + key),
                    role=role,
                )
    description = "VPN 客户端多次重新登录及重启后仍提示账号未授权，无法连接公司网络。"
    for org, owner in (("a", "wang"), ("b", "sun")):
        created = await ensure(
            Ticket,
            "ticket-" + org,
            organization_id=demo_id("org-" + org),
            submitted_by_membership_id=demo_id("member-" + owner),
            submission_key=demo_id("submission-" + org),
            title="VPN 账号未授权",
            description=description,
            category="vpn",
            impact="individual",
        )
        if created:
            await ensure(
                TicketEvent,
                "ticket-event-" + org,
                organization_id=demo_id("org-" + org),
                ticket_id=demo_id("ticket-" + org),
                actor_membership_id=demo_id("member-" + owner),
                event_type="created",
                details={"source": "demo_seed"},
            )
    created = await ensure(
        TicketDraft,
        "draft-a",
        organization_id=demo_id("org-a"),
        owner_membership_id=demo_id("member-wang"),
    )
    if created:
        await ensure(
            DraftRevision,
            "draft-a-v1",
            organization_id=demo_id("org-a"),
            draft_id=demo_id("draft-a"),
            revision_number=1,
            title="VPN 账号未授权",
            description=description,
            category="vpn",
            impact="individual",
        )
        await connection.execute(
            update(TicketDraft)
            .where(TicketDraft.id == demo_id("draft-a"))
            .values(current_revision_id=demo_id("draft-a-v1"), status="pending_confirmation")
        )


async def main():
    env = PROJECT_ROOT / ".env"
    values = dotenv_values(env)
    password = values.get("DEMO_LOGIN_PASSWORD")
    if not password:
        password = secrets.token_hex(20)
        with env.open("a", encoding="utf-8") as file:
            file.write("\n# Local demonstration accounts\nDEMO_LOGIN_PASSWORD=" + password + "\n")
    engine = create_async_engine(MigrationSettings().database_url, hide_parameters=True)
    try:
        async with engine.begin() as connection:
            await seed(connection, password)
    finally:
        await engine.dispose()
    print(
        "Demo rows ready: 2 organizations, 7 users, 8 memberships, 9 roles, 3 "
        "knowledge bases, 2 tickets and 1 draft."
    )
    print("Existing rows were not overwritten. The demo password is stored only in .env.")


if __name__ == "__main__":
    asyncio.run(main())
