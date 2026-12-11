"""Exercise real PostgreSQL constraints in a disposable, explicitly named database."""

import asyncio
import os
import re
import uuid
from pathlib import Path

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import insert, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.db.migration_config import MigrationSettings
from app.models import (
    DraftApproval,
    DraftRevision,
    Membership,
    MembershipRole,
    Organization,
    Ticket,
    TicketDraft,
    User,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("KNOWOPS_RUN_DB_TESTS") != "1", reason="Requires local PostgreSQL"
    ),
]


@pytest.fixture(scope="module")
def schema_url():
    settings = MigrationSettings()
    name = "knowops_test_" + uuid.uuid4().hex[:12]
    assert re.fullmatch(r"knowops_test_[0-9a-f]{12}", name)
    url = settings.database_url.set(database=name)

    async def admin(sql):
        connection = await asyncpg.connect(
            host=settings.database_host,
            port=settings.database_port,
            user=settings.database_user,
            password=settings.database_password.get_secret_value(),
            database=settings.database_name,
        )
        try:
            await connection.execute(sql)
        finally:
            await connection.close()

    asyncio.run(admin(f'CREATE DATABASE "{name}"'))
    try:
        config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        config.attributes["database_url"] = url
        command.upgrade(config, "head")
        command.check(config)
        command.downgrade(config, "base")
        command.upgrade(config, "head")
        yield url
    finally:
        asyncio.run(admin(f'DROP DATABASE "{name}"'))


async def fixture_rows(connection):
    a, b, owner, handler, other = [uuid.uuid4() for _ in range(5)]
    for oid in (a, b):
        await connection.execute(
            insert(Organization).values(id=oid, slug="t-" + oid.hex, name="Test organization")
        )
    for mid, org, role in ((owner, a, "employee"), (handler, a, "handler"), (other, b, "employee")):
        user = uuid.uuid4()
        await connection.execute(
            insert(User).values(
                id=user,
                email=user.hex + "@example.test",
                display_name="Test member",
                password_hash="$argon2id$not-a-login-credential",
            )
        )
        await connection.execute(
            insert(Membership).values(id=mid, organization_id=org, user_id=user)
        )
        await connection.execute(
            insert(MembershipRole).values(organization_id=org, membership_id=mid, role=role)
        )
    return dict(a=a, b=b, owner=owner, handler=handler, other=other)


def run(url, action):
    async def execute():
        engine = create_async_engine(url, poolclass=NullPool, hide_parameters=True)
        try:
            async with engine.begin() as connection:
                rows = await fixture_rows(connection)
                await action(connection, rows)
        finally:
            await engine.dispose()

    asyncio.run(execute())


def ticket_values(rows, **overrides):
    values = dict(
        organization_id=rows["a"],
        submitted_by_membership_id=rows["owner"],
        submission_key=uuid.uuid4(),
        title="VPN account failure",
        description="The client still cannot connect after restarting and signing in again.",
        category="vpn",
        impact="individual",
    )
    return values | overrides


async def rejected(connection, statement):
    with pytest.raises(IntegrityError):
        async with connection.begin_nested():
            await connection.execute(statement)


def test_cross_organization_membership_reference_is_rejected(schema_url):
    async def action(c, r):
        await rejected(
            c,
            insert(MembershipRole).values(
                organization_id=r["a"], membership_id=r["other"], role="handler"
            ),
        )
        await rejected(
            c, insert(Ticket).values(**ticket_values(r, submitted_by_membership_id=r["other"]))
        )

    run(schema_url, action)


def test_duplicate_submission_and_invalid_title_are_rejected(schema_url):
    async def action(c, r):
        values = ticket_values(r)
        await c.execute(insert(Ticket).values(**values))
        await rejected(c, insert(Ticket).values(**values))
        await rejected(c, insert(Ticket).values(**ticket_values(r, title="bad")))

    run(schema_url, action)


def test_ticket_lifecycle_and_immutable_closed_record(schema_url):
    async def action(c, r):
        tid = (
            await c.execute(insert(Ticket).values(**ticket_values(r)).returning(Ticket.id))
        ).scalar_one()
        await rejected(
            c, update(Ticket).where(Ticket.id == tid).values(status="resolved", version=2)
        )
        await c.execute(
            update(Ticket)
            .where(Ticket.id == tid)
            .values(assigned_to_membership_id=r["handler"], status="in_progress", version=2)
        )
        await c.execute(
            update(Ticket)
            .where(Ticket.id == tid)
            .values(
                status="resolved",
                resolution="Restored the account permissions successfully.",
                version=3,
            )
        )
        await c.execute(update(Ticket).where(Ticket.id == tid).values(status="closed", version=4))
        await rejected(c, update(Ticket).where(Ticket.id == tid).values(priority="high", version=5))
        await rejected(c, text("DELETE FROM knowops.tickets WHERE id=:id").bindparams(id=tid))

    run(schema_url, action)


async def pending_draft(c, r, expired=False):
    did = uuid.uuid4()
    rid = uuid.uuid4()
    await c.execute(
        insert(TicketDraft).values(id=did, organization_id=r["a"], owner_membership_id=r["owner"])
    )
    values = ticket_values(r)
    fields = {k: values[k] for k in ("title", "description", "category", "impact")}
    extra = (
        {
            "created_at": text("now()-interval '25 hours'"),
            "expires_at": text("now()-interval '1 hour'"),
        }
        if expired
        else {}
    )
    await c.execute(
        insert(DraftRevision).values(
            id=rid, organization_id=r["a"], draft_id=did, revision_number=1, **fields, **extra
        )
    )
    await c.execute(
        update(TicketDraft)
        .where(TicketDraft.id == did)
        .values(current_revision_id=rid, status="pending_confirmation")
    )
    return did, rid, fields


def test_approved_ticket_matches_immutable_snapshot(schema_url):
    async def action(c, r):
        did, rid, fields = await pending_draft(c, r)
        aid = (
            await c.execute(
                insert(DraftApproval)
                .values(
                    organization_id=r["a"],
                    draft_id=did,
                    revision_id=rid,
                    actor_membership_id=r["owner"],
                    decision="approved",
                )
                .returning(DraftApproval.id)
            )
        ).scalar_one()
        values = ticket_values(
            r, source="agent", draft_id=did, draft_revision_id=rid, draft_approval_id=aid
        )
        await rejected(c, insert(Ticket).values(**(values | {"title": "Changed after approval"})))
        await rejected(
            c, update(DraftRevision).where(DraftRevision.id == rid).values(title="Changed snapshot")
        )
        await c.execute(insert(Ticket).values(**values))
        state = (
            await c.execute(select(TicketDraft.status).where(TicketDraft.id == did))
        ).scalar_one()
        assert state == "submitted"

    run(schema_url, action)


def test_expired_and_wrong_owner_approvals_are_rejected(schema_url):
    async def action(c, r):
        did, rid, _ = await pending_draft(c, r, expired=True)
        await rejected(
            c,
            insert(DraftApproval).values(
                organization_id=r["a"],
                draft_id=did,
                revision_id=rid,
                actor_membership_id=r["owner"],
                decision="approved",
            ),
        )
        did, rid, _ = await pending_draft(c, r)
        await rejected(
            c,
            insert(DraftApproval).values(
                organization_id=r["a"],
                draft_id=did,
                revision_id=rid,
                actor_membership_id=r["handler"],
                decision="approved",
            ),
        )

    run(schema_url, action)


def test_old_revision_confirmation_is_rejected(schema_url):
    async def action(c, r):
        did, rid, fields = await pending_draft(c, r)
        new_id = uuid.uuid4()
        await c.execute(
            insert(DraftRevision).values(
                id=new_id, organization_id=r["a"], draft_id=did, revision_number=2, **fields
            )
        )
        await c.execute(
            update(TicketDraft).where(TicketDraft.id == did).values(current_revision_id=new_id)
        )
        await rejected(
            c,
            insert(DraftApproval).values(
                organization_id=r["a"],
                draft_id=did,
                revision_id=rid,
                actor_membership_id=r["owner"],
                decision="approved",
            ),
        )

    run(schema_url, action)


def test_schema_contains_business_tables_and_cyclic_foreign_keys(schema_url):
    async def action(c, r):
        count = (
            await c.execute(text("SELECT count(*) FROM pg_tables WHERE schemaname='knowops'"))
        ).scalar_one()
        assert count == 24
        names = set(
            (
                await c.execute(
                    text(
                        "SELECT conname FROM pg_constraint WHERE conname IN "
                        "('fk_documents_current_version','fk_drafts_current_revision')"
                    )
                )
            ).scalars()
        )
        assert len(names) == 2

    run(schema_url, action)
