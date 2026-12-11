"""Persist processing leases and publication statistics."""

import sqlalchemy as sa
from alembic import op

revision = "0007_document_processing"
down_revision = "0006_knowledge_uploads"
branch_labels = None
depends_on = None


def upgrade():
    for column in (
        sa.Column("lease_token", sa.Uuid(), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("chunk_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
    ):
        op.add_column("document_versions", column, schema="knowops")


def downgrade():
    for name in ("processed_at", "chunk_count", "lease_expires_at", "lease_token"):
        op.drop_column("document_versions", name, schema="knowops")
