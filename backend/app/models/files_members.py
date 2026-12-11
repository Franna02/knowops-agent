import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantEntity, tenant_constraints


class UploadedFile(TenantEntity, Base):
    __tablename__ = "uploaded_files"
    owner_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    filename: Mapped[str] = mapped_column(String(255))
    storage_key: Mapped[str] = mapped_column(String(64), unique=True)
    media_type: Mapped[str] = mapped_column(String(16))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    __table_args__ = tenant_constraints(
        ForeignKeyConstraint(
            ["organization_id", "owner_membership_id"],
            ["knowops.memberships.organization_id", "knowops.memberships.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "ticket_id"],
            ["knowops.tickets.organization_id", "knowops.tickets.id"],
        ),
        CheckConstraint("media_type IN ('image/png','image/jpeg')", name="image_type"),
        CheckConstraint("size_bytes BETWEEN 1 AND 5242880", name="file_size"),
        CheckConstraint("storage_key ~ '^[0-9a-f]{32}\\.bin$'", name="opaque_storage_key"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_format"),
    )


class MemberInvitation(TenantEntity, Base):
    __tablename__ = "member_invitations"
    email: Mapped[str] = mapped_column(String(254))
    roles: Mapped[list] = mapped_column(JSONB)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    invited_by_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    accepted_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("knowops.users.id")
    )
    __table_args__ = tenant_constraints(
        ForeignKeyConstraint(
            ["organization_id", "invited_by_membership_id"],
            ["knowops.memberships.organization_id", "knowops.memberships.id"],
        ),
        CheckConstraint(
            "email = lower(btrim(email)) AND position('@' in email)>1", name="email_normalized"
        ),
        CheckConstraint("token_hash ~ '^[0-9a-f]{64}$'", name="token_hash_format"),
        CheckConstraint(
            "jsonb_typeof(roles)='array' AND jsonb_array_length(roles) BETWEEN 1 AND 3 "
            'AND roles <@ \'["employee","handler","admin"]\'::jsonb',
            name="roles_values",
        ),
        CheckConstraint(
            "(accepted_at IS NULL) = (accepted_by_user_id IS NULL)", name="acceptance_pair"
        ),
    )
