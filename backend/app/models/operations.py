import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKeyConstraint, Integer, String, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import EMPTY_OBJECT, Base, TenantEntity, tenant_constraints


class AgentRun(TenantEntity, Base):
    __tablename__ = "agent_runs"
    owner_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    thread_id: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(24), server_default="queued")
    attempt: Mapped[int] = mapped_column(Integer, server_default="1")
    error_code: Mapped[str | None] = mapped_column(String(80))
    payload: Mapped[dict] = mapped_column(JSONB, server_default=EMPTY_OBJECT, default=dict)
    result: Mapped[dict] = mapped_column(JSONB, server_default=EMPTY_OBJECT, default=dict)
    lease_token: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = tenant_constraints(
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
        CheckConstraint(
            "status IN "
            "('queued','running','waiting_input','waiting_confirmation','succeeded','failed','cancelled')",
            name="status_values",
        ),
        CheckConstraint("attempt >= 1", name="positive_attempt"),
    )


class AuditEvent(TenantEntity, Base):
    __tablename__ = "audit_events"
    actor_membership_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    action: Mapped[str] = mapped_column(String(80))
    resource_type: Mapped[str] = mapped_column(String(40))
    resource_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    details: Mapped[dict] = mapped_column(JSONB, server_default=EMPTY_OBJECT)
    __table_args__ = tenant_constraints(
        ForeignKeyConstraint(
            ["organization_id", "actor_membership_id"],
            ["knowops.memberships.organization_id", "knowops.memberships.id"],
        ),
        CheckConstraint("jsonb_typeof(details) = 'object'", name="details_object"),
    )
