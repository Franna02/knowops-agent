"""Print a safe schema summary without exposing credentials or row contents."""

import asyncio
import sys
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db.migration_config import MigrationSettings  # noqa: E402


async def main():
    engine = create_async_engine(MigrationSettings().database_url, hide_parameters=True)
    try:
        async with engine.connect() as connection:
            result = await connection.execute(
                text("""
                SELECT schemaname, tablename FROM pg_tables
                WHERE schemaname NOT IN ('pg_catalog', 'information_schema')
                ORDER BY schemaname, tablename
            """)
            )
            rows = result.all()
            print(f"User tables: {len(rows)}")
            for schema, table in rows:
                print(f"{schema}.{table}")
            present = {(schema, table) for schema, table in rows}
            for table in (
                "organizations",
                "users",
                "memberships",
                "membership_roles",
                "knowledge_bases",
                "tickets",
                "ticket_drafts",
            ):
                if ("knowops", table) in present:
                    count = (
                        await connection.execute(text(f"SELECT count(*) FROM knowops.{table}"))
                    ).scalar_one()
                    print(f"Rows in {table}: {count}")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
