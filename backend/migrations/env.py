import asyncio

from alembic import context
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import create_async_engine

from app import models  # noqa: F401 -- register all business models
from app.db.base import Base
from app.db.migration_config import MigrationSettings

config = context.config
target_metadata = Base.metadata


def include_name(name, type_, parent_names):
    if type_ == "schema":
        return name == "knowops"
    return True


def configure(connection=None):
    options = dict(
        target_metadata=target_metadata,
        include_schemas=True,
        include_name=include_name,
        compare_type=True,
        compare_server_default=True,
        version_table_schema="public",
    )
    if connection is None:
        context.configure(url=MigrationSettings().database_url, literal_binds=True, **options)
    else:
        context.configure(connection=connection, **options)
    with context.begin_transaction():
        context.run_migrations()


async def run_online():
    # Programmatic test runs supply their own engine URL. No password goes into alembic.ini.
    url = config.attributes.get("database_url") or MigrationSettings().database_url
    engine = create_async_engine(url, poolclass=pool.NullPool, hide_parameters=True)
    try:
        async with engine.connect() as connection:
            await connection.run_sync(configure)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    configure()
else:
    asyncio.run(run_online())
