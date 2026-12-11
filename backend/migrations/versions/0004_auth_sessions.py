"""Persistent revocable login sessions.

Revision ID: 0004_auth_sessions
"""

import sqlalchemy as sa
from alembic import op

from app.db.migration_config import MigrationSettings

revision = "0004_auth_sessions"
down_revision = "0003_business_guards"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "auth_sessions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("knowops.users.id"), nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("selected_organization_id", sa.Uuid(), sa.ForeignKey("knowops.organizations.id")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("token_hash", name="uq_auth_sessions_token_hash"),
        sa.CheckConstraint(
            "token_hash ~ '^[0-9a-f]{64}$'", name="ck_auth_sessions_token_hash_format"
        ),
        sa.CheckConstraint("expires_at > created_at", name="ck_auth_sessions_positive_expiry"),
        schema="knowops",
    )
    role = op.get_bind().dialect.identifier_preparer.quote(MigrationSettings().application_user)
    op.execute(f"GRANT SELECT,INSERT,UPDATE ON knowops.auth_sessions TO {role}")
    op.execute("""CREATE FUNCTION knowops.revoke_invalid_sessions() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      IF TG_TABLE_NAME='users' THEN
        IF (OLD.is_active AND NOT NEW.is_active) OR NEW.password_hash IS DISTINCT FROM OLD.password_hash THEN
          UPDATE knowops.auth_sessions SET revoked_at=clock_timestamp() WHERE user_id=NEW.id AND revoked_at IS NULL;
        END IF;
      ELSIF TG_TABLE_NAME='memberships' THEN
        IF OLD.is_active AND NOT NEW.is_active THEN
          UPDATE knowops.auth_sessions SET revoked_at=clock_timestamp() WHERE user_id=NEW.user_id AND selected_organization_id=NEW.organization_id AND revoked_at IS NULL;
        END IF;
      ELSIF OLD.is_active AND NOT NEW.is_active THEN
        UPDATE knowops.auth_sessions SET revoked_at=clock_timestamp() WHERE selected_organization_id=NEW.id AND revoked_at IS NULL;
      END IF;
      RETURN NEW;
    END; $$""")
    for table in ("users", "memberships", "organizations"):
        op.execute(
            f"CREATE TRIGGER revoke_invalid_sessions AFTER UPDATE ON knowops.{table} FOR EACH ROW EXECUTE FUNCTION knowops.revoke_invalid_sessions()"
        )


def downgrade():
    for table in ("users", "memberships", "organizations"):
        op.execute(f"DROP TRIGGER revoke_invalid_sessions ON knowops.{table}")
    op.execute("DROP FUNCTION knowops.revoke_invalid_sessions()")
    op.drop_table("auth_sessions", schema="knowops")
