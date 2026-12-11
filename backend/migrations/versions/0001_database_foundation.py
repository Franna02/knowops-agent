"""Create the isolated business schema and vector extension.

Revision ID: 0001_foundation
"""

from alembic import op

revision = "0001_foundation"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("CREATE SCHEMA knowops")
    op.execute("CREATE SEQUENCE knowops.ticket_number_seq")
    op.execute("""
        CREATE FUNCTION knowops.valid_attachment_manifest(manifest jsonb)
        RETURNS boolean LANGUAGE plpgsql IMMUTABLE AS $$
        DECLARE item jsonb;
        BEGIN
            IF manifest IS NULL OR jsonb_typeof(manifest) <> 'array' THEN RETURN false; END IF;
            IF jsonb_array_length(manifest) > 3 THEN RETURN false; END IF;
            FOR item IN SELECT value FROM jsonb_array_elements(manifest) LOOP
                IF jsonb_typeof(item) <> 'object'
                   OR jsonb_typeof(item->'filename') IS DISTINCT FROM 'string'
                   OR jsonb_typeof(item->'storage_key') IS DISTINCT FROM 'string'
                   OR jsonb_typeof(item->'media_type') IS DISTINCT FROM 'string'
                   OR jsonb_typeof(item->'sha256') IS DISTINCT FROM 'string'
                   OR jsonb_typeof(item->'size_bytes') IS DISTINCT FROM 'number'
                THEN RETURN false; END IF;
                IF char_length(btrim(item->>'filename')) NOT BETWEEN 1 AND 255
                   OR char_length(btrim(item->>'storage_key')) NOT BETWEEN 1 AND 1024
                   OR item->>'media_type' NOT IN ('image/png','image/jpeg')
                   OR item->>'sha256' !~ '^[0-9a-f]{64}$'
                   OR item->>'size_bytes' !~ '^[0-9]+$'
                THEN RETURN false; END IF;
                IF (item->>'size_bytes')::numeric NOT BETWEEN 1 AND 5242880 THEN
                    RETURN false;
                END IF;
            END LOOP;
            RETURN (SELECT count(DISTINCT value->>'storage_key') = count(*)
                    FROM jsonb_array_elements(manifest));
        END;
        $$
    """)


def downgrade():
    op.execute("DROP FUNCTION knowops.valid_attachment_manifest(jsonb)")
    op.execute("DROP SEQUENCE knowops.ticket_number_seq")
    op.execute("DROP SCHEMA knowops")
    # Keep the extension: another schema in the same database may use it.
