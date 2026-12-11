-- Read-only verification. Business tables and extensions are created later
-- through versioned migrations, not through application startup hooks.
\pset pager off

SELECT 1 AS connection_ok;

SELECT current_database() AS database_name,
       current_user AS database_user,
       current_setting('server_version') AS postgres_version;

SELECT name, default_version AS available_version, installed_version
FROM pg_available_extensions
WHERE name = 'vector';

