import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, Entity, TenantEntity, tenant_constraints


class User(Entity, Base):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(String(254), unique=True)
    display_name: Mapped[str] = mapped_column(String(80))
    password_hash: Mapped[str] = mapped_column(String(512))
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    __table_args__ = (
        CheckConstraint(
            "email = lower(btrim(email)) AND position('@' in email) > 1", name="email_normalized"
        ),
        CheckConstraint(
            "char_length(btrim(display_name)) BETWEEN 1 AND 80", name="display_name_length"
        ),
        CheckConstraint("char_length(password_hash) >= 20", name="password_hash_length"),
    )


class Organization(Entity, Base):
    __tablename__ = "organizations"
    slug: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    __table_args__ = (
        CheckConstraint("slug ~ '^[a-z0-9][a-z0-9-]{0,79}$'", name="slug_format"),
        CheckConstraint("char_length(btrim(name)) BETWEEN 1 AND 120", name="name_length"),
    )


class Membership(TenantEntity, Base):
    __tablename__ = "memberships"
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("knowops.users.id", ondelete="RESTRICT")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    version: Mapped[int] = mapped_column(Integer, server_default="1", default=1)
    __mapper_args__ = {"version_id_col": version}
    __table_args__ = tenant_constraints(UniqueConstraint("organization_id", "user_id"))


class MembershipRole(TenantEntity, Base):
    __tablename__ = "membership_roles"
    membership_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    role: Mapped[str] = mapped_column(String(16))
    __table_args__ = tenant_constraints(
        ForeignKeyConstraint(
            ["organization_id", "membership_id"],
            ["knowops.memberships.organization_id", "knowops.memberships.id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("organization_id", "membership_id", "role"),
        CheckConstraint("role IN ('employee','handler','admin')", name="role_values"),
    )
