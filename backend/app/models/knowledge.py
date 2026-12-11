import uuid
from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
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

from app.db.base import EMPTY_OBJECT, Base, TenantEntity, tenant_constraints


class KnowledgeBase(TenantEntity, Base):
    __tablename__ = "knowledge_bases"
    slug: Mapped[str] = mapped_column(String(80))
    name: Mapped[str] = mapped_column(String(120))
    created_by_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    creation_key: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    creation_fingerprint: Mapped[str | None] = mapped_column(String(64))
    version: Mapped[int] = mapped_column(Integer, server_default="1", default=1)
    __mapper_args__ = {"version_id_col": version}
    __table_args__ = tenant_constraints(
        UniqueConstraint("organization_id", "created_by_membership_id", "creation_key"),
        UniqueConstraint("organization_id", "slug"),
        ForeignKeyConstraint(
            ["organization_id", "created_by_membership_id"],
            ["knowops.memberships.organization_id", "knowops.memberships.id"],
        ),
        CheckConstraint("char_length(btrim(name)) BETWEEN 1 AND 120", name="name_length"),
    )


class KnowledgeBaseRoleGrant(TenantEntity, Base):
    __tablename__ = "knowledge_base_role_grants"
    knowledge_base_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    role: Mapped[str] = mapped_column(String(16))
    __table_args__ = tenant_constraints(
        ForeignKeyConstraint(
            ["organization_id", "knowledge_base_id"],
            ["knowops.knowledge_bases.organization_id", "knowops.knowledge_bases.id"],
        ),
        UniqueConstraint("organization_id", "knowledge_base_id", "role"),
        CheckConstraint("role IN ('employee','handler')", name="role_values"),
    )


class Document(TenantEntity, Base):
    __tablename__ = "documents"
    knowledge_base_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    title: Mapped[str] = mapped_column(String(255))
    uploaded_by_membership_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    is_removed: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    current_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    version: Mapped[int] = mapped_column(Integer, server_default="1", default=1)
    __mapper_args__ = {"version_id_col": version}
    __table_args__ = tenant_constraints(
        ForeignKeyConstraint(
            ["organization_id", "knowledge_base_id"],
            ["knowops.knowledge_bases.organization_id", "knowops.knowledge_bases.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "uploaded_by_membership_id"],
            ["knowops.memberships.organization_id", "knowops.memberships.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "id", "current_version_id"],
            [
                "knowops.document_versions.organization_id",
                "knowops.document_versions.document_id",
                "knowops.document_versions.id",
            ],
            name="fk_documents_current_version",
            use_alter=True,
            deferrable=True,
            initially="DEFERRED",
        ),
        CheckConstraint("char_length(btrim(title)) BETWEEN 1 AND 255", name="title_length"),
        CheckConstraint("is_removed = (removed_at IS NOT NULL)", name="removed_timestamp"),
    )


class DocumentVersion(TenantEntity, Base):
    __tablename__ = "document_versions"
    document_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    version_number: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), server_default="queued")
    filename: Mapped[str] = mapped_column(String(255))
    storage_key: Mapped[str] = mapped_column(String(1024), unique=True)
    media_type: Mapped[str] = mapped_column(String(128))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    error_code: Mapped[str | None] = mapped_column(String(80))
    lease_token: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    chunk_count: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    upload_key: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    upload_fingerprint: Mapped[str | None] = mapped_column(String(64))
    uploaded_by_membership_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    __table_args__ = tenant_constraints(
        UniqueConstraint("organization_id", "uploaded_by_membership_id", "upload_key"),
        ForeignKeyConstraint(
            ["organization_id", "uploaded_by_membership_id"],
            ["knowops.memberships.organization_id", "knowops.memberships.id"],
        ),
        ForeignKeyConstraint(
            ["organization_id", "document_id"],
            ["knowops.documents.organization_id", "knowops.documents.id"],
        ),
        UniqueConstraint("organization_id", "document_id", "version_number"),
        UniqueConstraint("organization_id", "document_id", "id"),
        CheckConstraint("version_number >= 1", name="positive_version"),
        CheckConstraint("status IN ('queued','processing','ready','failed')", name="status_values"),
        CheckConstraint("size_bytes BETWEEN 1 AND 20971520", name="file_size"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_format"),
        CheckConstraint(
            "media_type IN "
            "('application/pdf','application/vnd.openxmlformats-officedocument.wordprocessingml.document','text/plain','text/markdown')",
            name="media_type_values",
        ),
    )


class DocumentChunk(TenantEntity, Base):
    __tablename__ = "document_chunks"
    document_version_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    chunk_index: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    page_number: Mapped[int | None] = mapped_column(Integer)
    section_title: Mapped[str | None] = mapped_column(String(255))
    attributes: Mapped[dict] = mapped_column(JSONB, server_default=EMPTY_OBJECT)
    embedding: Mapped[list[float] | None] = mapped_column(Vector())
    embedding_model: Mapped[str | None] = mapped_column(String(120))
    embedding_dimensions: Mapped[int | None] = mapped_column(Integer)
    __table_args__ = tenant_constraints(
        ForeignKeyConstraint(
            ["organization_id", "document_version_id"],
            ["knowops.document_versions.organization_id", "knowops.document_versions.id"],
        ),
        UniqueConstraint("organization_id", "document_version_id", "chunk_index"),
        CheckConstraint(
            "chunk_index >= 0 AND char_length(btrim(content)) > 0", name="chunk_content"
        ),
        CheckConstraint("page_number IS NULL OR page_number >= 1", name="page_number_positive"),
        CheckConstraint("jsonb_typeof(attributes) = 'object'", name="attributes_object"),
        CheckConstraint(
            "embedding IS NULL OR (embedding_model IS NOT NULL AND "
            "embedding_dimensions IS NOT NULL AND embedding_dimensions > 0 AND "
            "vector_dims(embedding) = embedding_dimensions)",
            name="embedding_shape",
        ),
    )
