"""Public ticket commands; identity, organization and status are server controlled."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Category = Literal["vpn", "network", "account", "software", "hardware", "other"]
Impact = Literal["individual", "team", "organization"]
Priority = Literal["low", "medium", "high"]
TicketStatus = Literal["pending", "in_progress", "resolved", "closed"]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=80)]
Description = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=20, max_length=2000)
]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=500)]
Resolution = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=10, max_length=2000)
]
Comment = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TicketCreate(Command):
    submission_key: UUID = Field(description="客户端生成并在重试时保持不变的提交标识")
    title: Title
    description: Description
    category: Category
    impact: Impact
    priority: Priority = "medium"
    attachment_ids: list[UUID] = Field(default_factory=list, max_length=3)

    @model_validator(mode="after")
    def distinct_attachments(self):
        if len(set(self.attachment_ids)) != len(self.attachment_ids):
            raise ValueError("不能重复选择同一附件")
        return self


class VersionCommand(Command):
    expected_version: int = Field(ge=1, strict=True, description="最近一次查询返回的工单 version")


class AssignTicket(VersionCommand):
    assigned_to_membership_id: UUID
    reason: Reason | None = None


class ResolveTicket(VersionCommand):
    resolution: Resolution


class ReopenTicket(VersionCommand):
    reason: Reason


class AddComment(VersionCommand):
    content: Comment


class UpdateClassification(VersionCommand):
    category: Category | None = None
    priority: Priority | None = None

    @model_validator(mode="after")
    def require_change(self):
        if self.category is None and self.priority is None:
            raise ValueError("至少填写类别或优先级")
        return self


class TicketView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    number: str = Field(validation_alias="ticket_number")
    title: str
    description: str
    category: Category
    impact: Impact
    priority: Priority
    status: TicketStatus
    source: Literal["form", "agent"]
    submitted_by_membership_id: UUID
    assigned_to_membership_id: UUID | None
    version: int
    resolution: str | None
    reopen_reason: str | None
    created_at: datetime
    resolved_at: datetime | None
    closed_at: datetime | None


class CommentView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    author_membership_id: UUID
    content: str
    created_at: datetime


class CommentResult(BaseModel):
    ticket: TicketView
    comment: CommentView


class EventView(BaseModel):
    id: UUID
    actor_membership_id: UUID | None
    event_type: str
    details: dict
    created_at: datetime
