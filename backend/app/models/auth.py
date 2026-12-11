import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, Entity


class AuthSession(Entity, Base):
    __tablename__ = "auth_sessions"
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("knowops.users.id"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    selected_organization_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("knowops.organizations.id")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint("token_hash ~ '^[0-9a-f]{64}$'", name="token_hash_format"),
        CheckConstraint("expires_at > created_at", name="positive_expiry"),
    )
