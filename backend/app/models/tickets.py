import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import EMPTY_ARRAY, EMPTY_OBJECT, Base, TenantEntity, tenant_constraints

CATEGORIES = "('vpn','network','account','software','hardware','other')"
IMPACTS = "('individual','team','organization')"
PRIORITIES = "('low','medium','high')"


class TicketDraft(TenantEntity, Base):
    __tablename__ = "ticket_drafts"
    owner_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    status: Mapped[str] = mapped_column(String(24), server_default="collecting")
    current_revision_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    __table_args__ = tenant_constraints(
        UniqueConstraint("organization_id", "id", "owner_membership_id"),
        ForeignKeyConstraint(
            ["organization_id", "owner_membership_id"],
            ["knowops.memberships.organization_id", "knowops.memberships.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "conversation_id", "owner_membership_id"],
            [
                "knowops.conversations.organization_id",
                "knowops.conversations.id",
                "knowops.conversations.owner_membership_id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "id", "current_revision_id"],
            [
                "knowops.draft_revisions.organization_id",
                "knowops.draft_revisions.draft_id",
                "knowops.draft_revisions.id",
            ],
            name="fk_drafts_current_revision",
            use_alter=True,
            deferrable=True,
            initially="DEFERRED",
        ),
        CheckConstraint(
            "status IN ('collecting','pending_confirmation','submitted','cancelled','expired')",
            name="status_values",
        ),
        CheckConstraint(
            "status NOT IN ('pending_confirmation','submitted') OR current_revision_id IS NOT NULL",
            name="current_revision_required",
        ),
    )


class DraftRevision(TenantEntity, Base):
    __tablename__ = "draft_revisions"
    draft_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    revision_number: Mapped[int] = mapped_column(Integer)
    title: Mapped[str | None] = mapped_column(String(80))
    description: Mapped[str | None] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(16))
    impact: Mapped[str | None] = mapped_column(String(16))
    priority: Mapped[str] = mapped_column(String(8), server_default="medium")
    attachments: Mapped[list] = mapped_column(JSONB, server_default=EMPTY_ARRAY)
    attachment_ids: Mapped[list] = mapped_column(JSONB, server_default=EMPTY_ARRAY, default=list)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now() + interval '24 hours'")
    )
    __table_args__ = tenant_constraints(
        ForeignKeyConstraint(
            ["organization_id", "draft_id"],
            ["knowops.ticket_drafts.organization_id", "knowops.ticket_drafts.id"],
        ),
        UniqueConstraint("organization_id", "draft_id", "revision_number"),
        UniqueConstraint("organization_id", "draft_id", "id"),
        CheckConstraint("revision_number >= 1", name="positive_revision"),
        CheckConstraint(f"category IS NULL OR category IN {CATEGORIES}", name="category_values"),
        CheckConstraint(f"impact IS NULL OR impact IN {IMPACTS}", name="impact_values"),
        CheckConstraint(f"priority IN {PRIORITIES}", name="priority_values"),
        CheckConstraint(
            "title IS NULL OR (title = btrim(title) AND char_length(title) <= 80)",
            name="title_length",
        ),
        CheckConstraint(
            "description IS NULL OR (description = btrim(description) AND "
            "char_length(description) <= 2000)",
            name="description_length",
        ),
        CheckConstraint("expires_at = created_at + interval '24 hours'", name="expiry_24_hours"),
        CheckConstraint(
            "knowops.valid_attachment_manifest(attachments)", name="attachment_manifest"
        ),
    )


class DraftApproval(TenantEntity, Base):
    __tablename__ = "draft_approvals"
    draft_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    revision_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    actor_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    decision: Mapped[str] = mapped_column(String(16))
    __table_args__ = tenant_constraints(
        ForeignKeyConstraint(
            ["organization_id", "draft_id", "revision_id"],
            [
                "knowops.draft_revisions.organization_id",
                "knowops.draft_revisions.draft_id",
                "knowops.draft_revisions.id",
            ],
        ),
        ForeignKeyConstraint(
            ["organization_id", "draft_id", "actor_membership_id"],
            [
                "knowops.ticket_drafts.organization_id",
                "knowops.ticket_drafts.id",
                "knowops.ticket_drafts.owner_membership_id",
            ],
        ),
        UniqueConstraint("organization_id", "draft_id", "revision_id"),
        UniqueConstraint("organization_id", "draft_id", "revision_id", "id", "actor_membership_id"),
        CheckConstraint("decision IN ('approved','rejected')", name="decision_values"),
    )


class Ticket(TenantEntity, Base):
    __tablename__ = "tickets"
    ticket_number: Mapped[str] = mapped_column(
        String(32),
        server_default=text("knowops.next_ticket_number()"),
    )
    submitted_by_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    assigned_to_membership_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    submission_key: Mapped[uuid.UUID] = mapped_column(Uuid)
    source: Mapped[str] = mapped_column(String(8), server_default="form")
    draft_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    draft_revision_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    draft_approval_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    title: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(16))
    impact: Mapped[str] = mapped_column(String(16))
    priority: Mapped[str] = mapped_column(String(8), server_default="medium")
    attachments: Mapped[list] = mapped_column(JSONB, server_default=EMPTY_ARRAY)
    status: Mapped[str] = mapped_column(String(16), server_default="pending")
    version: Mapped[int] = mapped_column(Integer, server_default="1", default=1)
    resolution: Mapped[str | None] = mapped_column(Text)
    reopen_reason: Mapped[str | None] = mapped_column(String(500))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __mapper_args__ = {"version_id_col": version}
    __table_args__ = tenant_constraints(
        ForeignKeyConstraint(
            ["organization_id", "submitted_by_membership_id"],
            ["knowops.memberships.organization_id", "knowops.memberships.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "assigned_to_membership_id"],
            ["knowops.memberships.organization_id", "knowops.memberships.id"],
        ),
        ForeignKeyConstraint(
            [
                "organization_id",
                "draft_id",
                "draft_revision_id",
                "draft_approval_id",
                "submitted_by_membership_id",
            ],
            [
                "knowops.draft_approvals.organization_id",
                "knowops.draft_approvals.draft_id",
                "knowops.draft_approvals.revision_id",
                "knowops.draft_approvals.id",
                "knowops.draft_approvals.actor_membership_id",
            ],
        ),
        UniqueConstraint("organization_id", "ticket_number"),
        UniqueConstraint("organization_id", "submitted_by_membership_id", "submission_key"),
        UniqueConstraint("organization_id", "draft_id"),
        CheckConstraint("source IN ('form','agent')", name="source_values"),
        CheckConstraint(
            "(source = 'form' AND draft_id IS NULL AND draft_revision_id IS NULL "
            "AND draft_approval_id IS NULL) OR (source = 'agent' AND draft_id IS "
            "NOT NULL AND draft_revision_id IS NOT NULL AND draft_approval_id IS "
            "NOT NULL)",
            name="source_approval",
        ),
        CheckConstraint(
            "title = btrim(title) AND char_length(title) BETWEEN 5 AND 80", name="title_length"
        ),
        CheckConstraint(
            "description = btrim(description) AND char_length(description) BETWEEN 20 AND 2000",
            name="description_length",
        ),
        CheckConstraint(f"category IN {CATEGORIES}", name="category_values"),
        CheckConstraint(f"impact IN {IMPACTS}", name="impact_values"),
        CheckConstraint(f"priority IN {PRIORITIES}", name="priority_values"),
        CheckConstraint(
            "status IN ('pending','in_progress','resolved','closed')", name="status_values"
        ),
        CheckConstraint("version >= 1", name="positive_version"),
        CheckConstraint(
            "status = 'pending' OR assigned_to_membership_id IS NOT NULL", name="assignee_required"
        ),
        CheckConstraint(
            "status NOT IN ('resolved','closed') OR (resolution IS NOT NULL AND "
            "char_length(btrim(resolution)) BETWEEN 10 AND 2000 AND resolved_at "
            "IS NOT NULL)",
            name="resolution_required",
        ),
        CheckConstraint("(status = 'closed') = (closed_at IS NOT NULL)", name="closed_timestamp"),
        CheckConstraint(
            "reopen_reason IS NULL OR char_length(btrim(reopen_reason)) BETWEEN 5 AND 500",
            name="reopen_reason_length",
        ),
        CheckConstraint(
            "knowops.valid_attachment_manifest(attachments)", name="attachment_manifest"
        ),
    )


class TicketComment(TenantEntity, Base):
    __tablename__ = "ticket_comments"
    ticket_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    author_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    content: Mapped[str] = mapped_column(Text)
    __table_args__ = tenant_constraints(
        ForeignKeyConstraint(
            ["organization_id", "ticket_id"],
            ["knowops.tickets.organization_id", "knowops.tickets.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "author_membership_id"],
            ["knowops.memberships.organization_id", "knowops.memberships.id"],
        ),
        CheckConstraint(
            "content = btrim(content) AND char_length(content) BETWEEN 1 AND 2000",
            name="content_length",
        ),
    )


class TicketEvent(TenantEntity, Base):
    __tablename__ = "ticket_events"
    ticket_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    actor_membership_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    event_type: Mapped[str] = mapped_column(String(40))
    details: Mapped[dict] = mapped_column(JSONB, server_default=EMPTY_OBJECT)
    __table_args__ = tenant_constraints(
        ForeignKeyConstraint(
            ["organization_id", "ticket_id"],
            ["knowops.tickets.organization_id", "knowops.tickets.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "actor_membership_id"],
            ["knowops.memberships.organization_id", "knowops.memberships.id"],
        ),
        CheckConstraint("jsonb_typeof(details) = 'object'", name="details_object"),
    )


class TicketAttachment(TenantEntity, Base):
    __tablename__ = "ticket_attachments"
    ticket_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    ordinal: Mapped[int] = mapped_column(Integer)
    filename: Mapped[str] = mapped_column(String(255))
    storage_key: Mapped[str] = mapped_column(String(1024))
    media_type: Mapped[str] = mapped_column(String(16))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    __table_args__ = tenant_constraints(
        ForeignKeyConstraint(
            ["organization_id", "ticket_id"],
            ["knowops.tickets.organization_id", "knowops.tickets.id"],
        ),
        UniqueConstraint("organization_id", "ticket_id", "ordinal"),
        CheckConstraint("ordinal BETWEEN 1 AND 3", name="ordinal_range"),
        CheckConstraint("size_bytes BETWEEN 1 AND 5242880", name="file_size"),
        CheckConstraint("media_type IN ('image/png','image/jpeg')", name="media_type_values"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_format"),
    )
