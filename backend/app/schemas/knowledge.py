import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints, field_validator

from app.schemas.tickets import Command, VersionCommand

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
GrantedRoles = Annotated[list[Literal["employee", "handler"]], Field(max_length=2)]


class CreateKnowledgeBase(Command):
    submission_key: uuid.UUID
    name: Name
    granted_roles: GrantedRoles = Field(default_factory=list)

    @field_validator("granted_roles")
    @classmethod
    def distinct(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("授权角色不能重复")
        return sorted(value)


class UpdateKnowledgeBase(VersionCommand):
    name: Name
    granted_roles: GrantedRoles
    _distinct = field_validator("granted_roles")(CreateKnowledgeBase.distinct.__func__)


class KnowledgeBaseView(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    version: int
    granted_roles: GrantedRoles
    document_count: int
    created_at: datetime


class DocumentVersionView(BaseModel):
    id: uuid.UUID
    version_number: int
    status: Literal["queued", "processing", "ready", "failed"]
    filename: str
    media_type: str
    size_bytes: int
    created_at: datetime
    error_code: str | None
    chunk_count: int
    processed_at: datetime | None


class DocumentView(BaseModel):
    id: uuid.UUID
    title: str
    knowledge_base_id: uuid.UUID
    current_version_id: uuid.UUID | None
    version: int
    is_removed: bool
    removed_at: datetime | None
    created_at: datetime
    current_version: DocumentVersionView | None
    latest_version: DocumentVersionView | None


class KnowledgeUploadResult(BaseModel):
    document: DocumentView
    uploaded_version: DocumentVersionView


class SearchKnowledge(Command):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    knowledge_base_id: uuid.UUID | None = None
    top_k: int = Field(default=5, ge=1, le=20, strict=True)
    min_score: float = Field(default=0.35, ge=-1, le=1, allow_inf_nan=False)


class SearchHit(BaseModel):
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    filename: str
    version_id: uuid.UUID
    version_number: int
    content: str
    page_number: int | None
    section_title: str | None
    score: float


class SearchResult(BaseModel):
    model: str
    hits: list[SearchHit]


class AnswerEvidence(BaseModel):
    source_id: int
    quote: str


class AnswerClaim(BaseModel):
    text: str
    evidence: list[AnswerEvidence]


class KnowledgeAnswer(BaseModel):
    status: Literal["answered", "insufficient", "unavailable"]
    message: str
    error_code: str | None = None
    claims: list[AnswerClaim]
    hits: list[SearchHit]
