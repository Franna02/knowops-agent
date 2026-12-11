"""Shared PostgreSQL metadata and columns for business entities."""

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, MetaData, UniqueConstraint, Uuid, func, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

SCHEMA = "knowops"


class Base(DeclarativeBase):
    metadata = MetaData(
        schema=SCHEMA,
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        },
    )


class Entity:
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class TenantEntity(Entity):
    organization_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("knowops.organizations.id", ondelete="RESTRICT"), nullable=False
    )


def tenant_constraints(*constraints):
    """Expose a composite candidate key so child FKs can include organization ownership."""
    return (UniqueConstraint("organization_id", "id"), *constraints)


EMPTY_OBJECT = text("'{}'::jsonb")
EMPTY_ARRAY = text("'[]'::jsonb")
