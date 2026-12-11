import uuid
from typing import Literal

from pydantic import Field, model_validator

from app.schemas.tickets import Category, Command, Impact, Priority, TicketCreate


class NewConversation(Command):
    id: uuid.UUID
    title: str = Field(default="新会话", min_length=1, max_length=120)


class SendMessage(Command):
    request_id: uuid.UUID
    expected_version: int = Field(ge=1, strict=True)
    content: str = Field(min_length=1, max_length=2000)
    mode: Literal["answer", "ticket"] = "answer"
    knowledge_base_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def question_length(self):
        self.content = self.content.strip()
        if not self.content:
            raise ValueError("消息不能为空")
        if self.mode == "answer" and len(self.content) > 300:
            raise ValueError("知识问答问题不能超过 300 字符")
        return self


class TicketFields(Command):
    title: str | None = Field(default=None, max_length=80)
    description: str | None = Field(default=None, max_length=2000)
    category: Category | None = None
    impact: Impact | None = None
    priority: Priority = "medium"


class EditDraft(TicketFields):
    expected_revision_id: uuid.UUID | None
    attachment_ids: list[uuid.UUID] = Field(default_factory=list, max_length=3)


class ConfirmDraft(Command):
    revision_id: uuid.UUID


def complete(fields):
    try:
        TicketCreate(submission_key=uuid.uuid4(), **fields)
        return True
    except ValueError:
        return False


def missing_field_names(fields) -> list[str]:
    """Fields the assistant must ask for before a draft can be confirmed."""
    missing = []
    if not fields.title or len(fields.title) < 5:
        missing.append("title")
    if not fields.description or len(fields.description) < 20:
        missing.append("description")
    if not fields.category:
        missing.append("category")
    if not fields.impact:
        missing.append("impact")
    return missing
