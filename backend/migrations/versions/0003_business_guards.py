"""Protect approval snapshots, ticket transitions and application privileges.

Revision ID: 0003_business_guards
Revises: 0002_business_tables
"""

from alembic import op

from app.db.migration_config import MigrationSettings

revision = "0003_business_guards"
down_revision = "0002_business_tables"
branch_labels = None
depends_on = None

IMMUTABLE_TABLES = (
    "draft_revisions",
    "draft_approvals",
    "ticket_events",
    "audit_events",
    "ticket_comments",
    "ticket_attachments",
)
MUTABLE_TABLES = (
    "users",
    "organizations",
    "memberships",
    "membership_roles",
    "knowledge_bases",
    "knowledge_base_role_grants",
    "documents",
    "document_versions",
    "document_chunks",
    "conversations",
    "messages",
    "message_citations",
    "ticket_drafts",
    "tickets",
    "agent_runs",
)


def upgrade():
    op.execute("""
        CREATE FUNCTION knowops.reject_mutation() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'This record is immutable' USING ERRCODE = '23514';
        END; $$
    """)
    for table in IMMUTABLE_TABLES:
        op.execute(
            f"CREATE TRIGGER protect_immutable BEFORE UPDATE OR DELETE ON knowops.{table} "
            "FOR EACH ROW EXECUTE FUNCTION knowops.reject_mutation()"
        )
    op.execute(
        "CREATE TRIGGER protect_ticket_delete BEFORE DELETE ON knowops.tickets "
        "FOR EACH ROW EXECUTE FUNCTION knowops.reject_mutation()"
    )

    op.execute("""
        CREATE FUNCTION knowops.guard_draft() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE old_number integer; new_number integer;
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF NEW.status <> 'collecting' THEN
                    RAISE EXCEPTION 'New drafts start in collecting' USING ERRCODE = '23514';
                END IF;
                RETURN NEW;
            END IF;
            IF OLD.status IN ('submitted','cancelled','expired') THEN
                RAISE EXCEPTION 'Draft is terminal' USING ERRCODE = '23514';
            END IF;
            IF ROW(NEW.id,NEW.organization_id,NEW.owner_membership_id,NEW.conversation_id,NEW.created_at)
                IS DISTINCT FROM
               ROW(OLD.id,OLD.organization_id,OLD.owner_membership_id,OLD.conversation_id,OLD.created_at)
            THEN RAISE EXCEPTION 'Draft ownership is immutable' USING ERRCODE = '23514'; END IF;
            IF NEW.current_revision_id IS DISTINCT FROM OLD.current_revision_id THEN
                SELECT revision_number INTO new_number FROM knowops.draft_revisions
                 WHERE organization_id = NEW.organization_id AND draft_id = NEW.id
                   AND id = NEW.current_revision_id;
                SELECT revision_number INTO old_number FROM knowops.draft_revisions
                 WHERE organization_id = OLD.organization_id AND draft_id = OLD.id
                   AND id = OLD.current_revision_id;
                IF new_number IS NULL OR new_number <> COALESCE(old_number,0) + 1 THEN
                    RAISE EXCEPTION 'Draft revisions must advance by one' USING ERRCODE = '23514';
                END IF;
            END IF;
            IF NEW.status = 'submitted' AND NOT EXISTS (
                SELECT 1 FROM knowops.tickets WHERE organization_id = NEW.organization_id
                  AND draft_id = NEW.id AND draft_revision_id = NEW.current_revision_id
            ) THEN RAISE EXCEPTION 'Submitted draft requires a ticket' USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END; $$
    """)
    op.execute(
        "CREATE TRIGGER check_draft BEFORE INSERT OR UPDATE ON knowops.ticket_drafts "
        "FOR EACH ROW EXECUTE FUNCTION knowops.guard_draft()"
    )

    op.execute("""
        CREATE FUNCTION knowops.guard_approval() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE draft knowops.ticket_drafts%ROWTYPE; rev knowops.draft_revisions%ROWTYPE;
        BEGIN
            SELECT * INTO draft FROM knowops.ticket_drafts
             WHERE organization_id = NEW.organization_id AND id = NEW.draft_id FOR UPDATE;
            IF NOT FOUND OR draft.status <> 'pending_confirmation'
               OR draft.current_revision_id IS DISTINCT FROM NEW.revision_id
               OR draft.owner_membership_id IS DISTINCT FROM NEW.actor_membership_id THEN
                RAISE EXCEPTION 'Approval must target the owners current pending revision'
                    USING ERRCODE = '23514';
            END IF;
            SELECT * INTO rev FROM knowops.draft_revisions
             WHERE organization_id = NEW.organization_id AND draft_id = NEW.draft_id
               AND id = NEW.revision_id;
            IF NOT FOUND OR rev.expires_at <= clock_timestamp() THEN
                RAISE EXCEPTION 'Draft revision expired or missing' USING ERRCODE = '23514';
            END IF;
            IF NEW.decision = 'approved' AND (
                COALESCE(char_length(rev.title),0) NOT BETWEEN 5 AND 80
                OR COALESCE(char_length(rev.description),0) NOT BETWEEN 20 AND 2000
                OR rev.category IS NULL OR rev.impact IS NULL
            ) THEN RAISE EXCEPTION 'Approval requires complete ticket fields' USING ERRCODE = '23514';
            END IF;
            NEW.created_at := clock_timestamp();
            RETURN NEW;
        END; $$
    """)
    op.execute(
        "CREATE TRIGGER check_approval BEFORE INSERT ON knowops.draft_approvals "
        "FOR EACH ROW EXECUTE FUNCTION knowops.guard_approval()"
    )

    op.execute("""
        CREATE FUNCTION knowops.guard_ticket() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE draft knowops.ticket_drafts%ROWTYPE;
                rev knowops.draft_revisions%ROWTYPE; approved boolean;
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF NEW.status <> 'pending' OR NEW.version <> 1 OR NEW.resolution IS NOT NULL
                   OR NEW.resolved_at IS NOT NULL OR NEW.closed_at IS NOT NULL THEN
                    RAISE EXCEPTION 'Tickets must start pending at version one'
                        USING ERRCODE = '23514';
                END IF;
                IF NEW.source = 'agent' THEN
                    SELECT * INTO draft FROM knowops.ticket_drafts
                      WHERE organization_id = NEW.organization_id AND id = NEW.draft_id FOR UPDATE;
                    IF NOT FOUND OR draft.status <> 'pending_confirmation'
                       OR draft.current_revision_id IS DISTINCT FROM NEW.draft_revision_id THEN
                        RAISE EXCEPTION 'Ticket draft is no longer current' USING ERRCODE = '23514';
                    END IF;
                    SELECT decision = 'approved' INTO approved FROM knowops.draft_approvals
                     WHERE organization_id = NEW.organization_id AND id = NEW.draft_approval_id
                       AND draft_id = NEW.draft_id AND revision_id = NEW.draft_revision_id
                       AND actor_membership_id = NEW.submitted_by_membership_id;
                    SELECT * INTO rev FROM knowops.draft_revisions
                     WHERE organization_id = NEW.organization_id AND id = NEW.draft_revision_id
                       AND draft_id = NEW.draft_id;
                    IF approved IS DISTINCT FROM true OR rev.id IS NULL
                       OR rev.expires_at <= clock_timestamp()
                       OR ROW(NEW.title,NEW.description,NEW.category,NEW.impact,NEW.priority,NEW.attachments)
                          IS DISTINCT FROM
                          ROW(rev.title,rev.description,rev.category,rev.impact,rev.priority,rev.attachments)
                    THEN RAISE EXCEPTION 'Ticket must match an approved unexpired snapshot'
                        USING ERRCODE = '23514'; END IF;
                END IF;
            ELSE
                IF OLD.status = 'closed' THEN
                    RAISE EXCEPTION 'Closed ticket is immutable' USING ERRCODE = '23514';
                END IF;
                IF ROW(NEW.id,NEW.organization_id,NEW.submitted_by_membership_id,NEW.submission_key,
                       NEW.source,NEW.draft_id,NEW.draft_revision_id,NEW.draft_approval_id,
                       NEW.title,NEW.description,NEW.impact,NEW.attachments,NEW.ticket_number,NEW.created_at)
                   IS DISTINCT FROM
                   ROW(OLD.id,OLD.organization_id,OLD.submitted_by_membership_id,OLD.submission_key,
                       OLD.source,OLD.draft_id,OLD.draft_revision_id,OLD.draft_approval_id,
                       OLD.title,OLD.description,OLD.impact,OLD.attachments,OLD.ticket_number,OLD.created_at)
                THEN RAISE EXCEPTION 'Ticket submission is immutable' USING ERRCODE = '23514'; END IF;
                IF NEW.version <> OLD.version + 1 THEN
                    RAISE EXCEPTION 'Ticket version must increase by one' USING ERRCODE = '23514';
                END IF;
                IF NEW.status <> OLD.status AND NOT (
                    (OLD.status = 'pending' AND NEW.status = 'in_progress') OR
                    (OLD.status = 'in_progress' AND NEW.status = 'resolved') OR
                    (OLD.status = 'resolved' AND NEW.status IN ('in_progress','closed'))
                ) THEN RAISE EXCEPTION 'Invalid ticket transition' USING ERRCODE = '23514'; END IF;
                IF NEW.assigned_to_membership_id IS DISTINCT FROM OLD.assigned_to_membership_id
                   AND OLD.status NOT IN ('pending','in_progress') THEN
                    RAISE EXCEPTION 'Cannot reassign this ticket status' USING ERRCODE = '23514';
                END IF;
                IF OLD.status = 'resolved' AND NEW.status = 'in_progress' THEN
                    IF COALESCE(char_length(btrim(NEW.reopen_reason)),0) NOT BETWEEN 5 AND 500 THEN
                        RAISE EXCEPTION 'Reopening requires a reason' USING ERRCODE = '23514';
                    END IF;
                    NEW.resolved_at := NULL;
                END IF;
                IF NEW.status = 'resolved' AND OLD.status <> 'resolved' THEN
                    NEW.resolved_at := clock_timestamp();
                END IF;
                IF NEW.status = 'closed' THEN NEW.closed_at := clock_timestamp(); END IF;
            END IF;
            IF NEW.assigned_to_membership_id IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM knowops.memberships m
                JOIN knowops.users u ON u.id = m.user_id
                JOIN knowops.membership_roles r
                  ON r.organization_id = m.organization_id AND r.membership_id = m.id
                WHERE m.organization_id = NEW.organization_id AND m.id = NEW.assigned_to_membership_id
                  AND m.is_active AND u.is_active AND r.role = 'handler'
            ) THEN RAISE EXCEPTION 'Assignee must be an active handler in this organization'
                USING ERRCODE = '23514'; END IF;
            RETURN NEW;
        END; $$
    """)
    op.execute(
        "CREATE TRIGGER check_ticket BEFORE INSERT OR UPDATE ON knowops.tickets "
        "FOR EACH ROW EXECUTE FUNCTION knowops.guard_ticket()"
    )
    op.execute("""
        CREATE FUNCTION knowops.mark_draft_submitted() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.source = 'agent' THEN
                UPDATE knowops.ticket_drafts SET status = 'submitted'
                 WHERE organization_id = NEW.organization_id AND id = NEW.draft_id;
            END IF;
            RETURN NEW;
        END; $$
    """)
    op.execute(
        "CREATE TRIGGER submit_draft AFTER INSERT ON knowops.tickets "
        "FOR EACH ROW EXECUTE FUNCTION knowops.mark_draft_submitted()"
    )

    op.execute("""
        CREATE FUNCTION knowops.guard_ticket_child() RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE ticket knowops.tickets%ROWTYPE; expected jsonb;
        BEGIN
            SELECT * INTO ticket FROM knowops.tickets
             WHERE organization_id = NEW.organization_id AND id = NEW.ticket_id FOR SHARE;
            IF NOT FOUND OR ticket.status = 'closed' THEN
                RAISE EXCEPTION 'Ticket is closed or missing' USING ERRCODE = '23514';
            END IF;
            IF TG_TABLE_NAME = 'ticket_comments' THEN
                IF NEW.author_membership_id IS DISTINCT FROM ticket.submitted_by_membership_id
                   AND NEW.author_membership_id IS DISTINCT FROM ticket.assigned_to_membership_id
                   AND NOT EXISTS (SELECT 1 FROM knowops.membership_roles WHERE
                       organization_id = NEW.organization_id AND membership_id = NEW.author_membership_id
                       AND role = 'admin') THEN
                    RAISE EXCEPTION 'Comment author cannot access this ticket' USING ERRCODE = '23514';
                END IF;
            ELSE
                expected := ticket.attachments -> (NEW.ordinal - 1);
                IF expected IS NULL OR ROW(NEW.filename,NEW.storage_key,NEW.media_type,NEW.size_bytes,NEW.sha256)
                  IS DISTINCT FROM ROW(expected->>'filename',expected->>'storage_key',
                     expected->>'media_type',(expected->>'size_bytes')::integer,expected->>'sha256')
                THEN RAISE EXCEPTION 'Attachment must match confirmed manifest' USING ERRCODE = '23514';
                END IF;
            END IF;
            RETURN NEW;
        END; $$
    """)
    for table in ("ticket_comments", "ticket_attachments"):
        op.execute(
            f"CREATE TRIGGER check_ticket_child BEFORE INSERT ON knowops.{table} "
            "FOR EACH ROW EXECUTE FUNCTION knowops.guard_ticket_child()"
        )

    connection = op.get_bind()
    role = connection.dialect.identifier_preparer.quote(MigrationSettings().application_user)
    op.execute(f"GRANT USAGE ON SCHEMA knowops TO {role}")
    op.execute(f"GRANT USAGE ON SEQUENCE knowops.ticket_number_seq TO {role}")
    for table in IMMUTABLE_TABLES:
        op.execute(f"GRANT SELECT, INSERT ON knowops.{table} TO {role}")
    for table in MUTABLE_TABLES:
        op.execute(f"GRANT SELECT, INSERT, UPDATE ON knowops.{table} TO {role}")
    for table in ("membership_roles", "knowledge_base_role_grants"):
        op.execute(f"GRANT DELETE ON knowops.{table} TO {role}")


def downgrade():
    for table in ("ticket_comments", "ticket_attachments"):
        op.execute(f"DROP TRIGGER check_ticket_child ON knowops.{table}")
    op.execute("DROP TRIGGER submit_draft ON knowops.tickets")
    op.execute("DROP TRIGGER check_ticket ON knowops.tickets")
    op.execute("DROP TRIGGER check_approval ON knowops.draft_approvals")
    op.execute("DROP TRIGGER check_draft ON knowops.ticket_drafts")
    op.execute("DROP TRIGGER protect_ticket_delete ON knowops.tickets")
    for table in IMMUTABLE_TABLES:
        op.execute(f"DROP TRIGGER protect_immutable ON knowops.{table}")
    for function in (
        "guard_ticket_child",
        "mark_draft_submitted",
        "guard_ticket",
        "guard_approval",
        "guard_draft",
        "reject_mutation",
    ):
        op.execute(f"DROP FUNCTION knowops.{function}()")
    connection = op.get_bind()
    role = connection.dialect.identifier_preparer.quote(MigrationSettings().application_user)
    for table in (*IMMUTABLE_TABLES, *MUTABLE_TABLES):
        op.execute(f"REVOKE ALL ON knowops.{table} FROM {role}")
    op.execute(f"REVOKE ALL ON SEQUENCE knowops.ticket_number_seq FROM {role}")
    op.execute(f"REVOKE USAGE ON SCHEMA knowops FROM {role}")
