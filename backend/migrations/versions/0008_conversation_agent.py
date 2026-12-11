"""Conversation revisions, durable agent requests and draft attachment identities."""

import sqlalchemy as sa
from alembic import op

revision = "0008_conversation_agent"
down_revision = "0007_document_processing"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "message_citations",
        sa.Column("source_number", sa.Integer(), nullable=False, server_default="1"),
        schema="knowops",
    )
    op.add_column(
        "conversations",
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        schema="knowops",
    )
    op.add_column(
        "draft_revisions",
        sa.Column(
            "attachment_ids",
            sa.dialects.postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        schema="knowops",
    )
    for column in (
        sa.Column(
            "payload",
            sa.dialects.postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "result",
            sa.dialects.postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("lease_token", sa.Uuid(), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    ):
        op.add_column("agent_runs", column, schema="knowops")


def downgrade():
    op.drop_column("message_citations", "source_number", schema="knowops")
    for name in ("lease_expires_at", "lease_token", "result", "payload"):
        op.drop_column("agent_runs", name, schema="knowops")
    op.drop_column("draft_revisions", "attachment_ids", schema="knowops")
    op.drop_column("conversations", "version", schema="knowops")
