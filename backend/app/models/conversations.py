import uuid

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TenantEntity, tenant_constraints


class Conversation(TenantEntity, Base):
    __tablename__ = "conversations"
    owner_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    title: Mapped[str] = mapped_column(String(120), server_default="新会话")
    version: Mapped[int] = mapped_column(Integer, server_default="1", default=1)
    is_archived: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    __table_args__ = tenant_constraints(
        ForeignKeyConstraint(
            ["organization_id", "owner_membership_id"],
            ["knowops.memberships.organization_id", "knowops.memberships.id"],
        ),
        UniqueConstraint("organization_id", "id", "owner_membership_id"),
    )


class Message(TenantEntity, Base):
    __tablename__ = "messages"
    conversation_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    sender_membership_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    __table_args__ = tenant_constraints(
        ForeignKeyConstraint(
            ["organization_id", "conversation_id"],
            ["knowops.conversations.organization_id", "knowops.conversations.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "conversation_id", "sender_membership_id"],
            [
                "knowops.conversations.organization_id",
                "knowops.conversations.id",
                "knowops.conversations.owner_membership_id",
            ],
        ),
        CheckConstraint("role IN ('user','assistant','system','tool')", name="role_values"),
        CheckConstraint(
            "(role = 'user' AND sender_membership_id IS NOT NULL) OR (role <> "
            "'user' AND sender_membership_id IS NULL)",
            name="sender_role",
        ),
        CheckConstraint("char_length(btrim(content)) > 0", name="content_not_blank"),
    )


class MessageCitation(TenantEntity, Base):
    __tablename__ = "message_citations"
    message_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    document_chunk_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    source_number: Mapped[int] = mapped_column(Integer, server_default="1", default=1)
    __table_args__ = tenant_constraints(
        ForeignKeyConstraint(
            ["organization_id", "message_id"],
            ["knowops.messages.organization_id", "knowops.messages.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "document_chunk_id"],
            ["knowops.document_chunks.organization_id", "knowops.document_chunks.id"],
        ),
        UniqueConstraint("organization_id", "message_id", "document_chunk_id"),
    )
