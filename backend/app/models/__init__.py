"""Import all mapped classes so Alembic sees the complete schema."""

from app.models.auth import AuthSession
from app.models.conversations import Conversation, Message, MessageCitation
from app.models.files_members import MemberInvitation, UploadedFile
from app.models.identity import Membership, MembershipRole, Organization, User
from app.models.knowledge import (
    Document,
    DocumentChunk,
    DocumentVersion,
    KnowledgeBase,
    KnowledgeBaseRoleGrant,
)
from app.models.operations import AgentRun, AuditEvent
from app.models.tickets import (
    DraftApproval,
    DraftRevision,
    Ticket,
    TicketAttachment,
    TicketComment,
    TicketDraft,
    TicketEvent,
)

__all__ = [
    "MemberInvitation",
    "UploadedFile",
    "AuthSession",
    "User",
    "Organization",
    "Membership",
    "MembershipRole",
    "KnowledgeBase",
    "KnowledgeBaseRoleGrant",
    "Document",
    "DocumentVersion",
    "DocumentChunk",
    "Conversation",
    "Message",
    "MessageCitation",
    "TicketDraft",
    "DraftRevision",
    "DraftApproval",
    "Ticket",
    "TicketComment",
    "TicketEvent",
    "TicketAttachment",
    "AgentRun",
    "AuditEvent",
]
