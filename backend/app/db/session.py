"""Own the connection pool for one application lifespan."""

import asyncio
from collections.abc import AsyncIterator

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings


class Database:
    def __init__(self, settings: Settings) -> None:
        # Engine construction is lazy: database downtime must not prevent /health/live.
        self.engine = create_async_engine(
            settings.database_url,
            echo=False,
            hide_parameters=True,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=5,
            pool_timeout=settings.database_connect_timeout,
            connect_args={
                "timeout": settings.database_connect_timeout,
                "command_timeout": settings.readiness_timeout,
            },
        )
        self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)
        self.readiness_timeout = settings.readiness_timeout

    async def check_connection(self) -> bool:
        # Bound both pool checkout and SQL execution, not only the query itself.
        async with asyncio.timeout(self.readiness_timeout), self.engine.connect() as connection:
            result = await connection.execute(text("SELECT 1"))
            return result.scalar_one() == 1

    async def close(self) -> None:
        await self.engine.dispose()


def get_database(request: Request) -> Database:
    return request.app.state.database


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Provide one session per request; business services commit their own transaction."""
    database = get_database(request)
    async with database.sessions() as session:
        yield session
