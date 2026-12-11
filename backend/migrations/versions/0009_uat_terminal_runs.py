"""Repair waiting summaries for drafts that reached a terminal state before UAT fixes."""

from alembic import op

revision = "0009_uat_terminal_runs"
down_revision = "0008_conversation_agent"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        UPDATE knowops.agent_runs r
        SET status=CASE d.status WHEN 'submitted' THEN 'succeeded'
                      WHEN 'cancelled' THEN 'cancelled' ELSE 'failed' END,
            error_code=CASE WHEN d.status='expired' THEN 'draft_expired' ELSE NULL END
        FROM knowops.ticket_drafts d
        WHERE r.organization_id=d.organization_id
          AND r.owner_membership_id=d.owner_membership_id
          AND r.result->>'draft_id'=d.id::text
          AND r.status IN ('waiting_input','waiting_confirmation')
          AND d.status IN ('submitted','cancelled','expired')
    """)


def downgrade():
    # Keep repaired business state; downgrade must not resurrect obsolete waiting states.
    pass
