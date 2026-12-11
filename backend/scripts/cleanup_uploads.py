"""Remove expired, unclaimed staging uploads. Dry-run unless --apply is supplied."""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from datetime import UTC, datetime  # noqa: E402

from sqlalchemy import delete, select  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.db.migration_config import MigrationSettings  # noqa: E402
from app.models import Organization, UploadedFile  # noqa: E402
from app.services.files import storage_path  # noqa: E402


async def run(apply):
    root = Settings().upload_root
    engine = create_async_engine(MigrationSettings().database_url, hide_parameters=True)
    removed = 0
    try:
        async with engine.begin() as connection:
            # Organization locks use the same ordering as all feature writes.
            orgs = (
                (
                    await connection.scalars(
                        select(Organization.id).order_by(Organization.id).with_for_update()
                    )
                ).all()
                if apply
                else []
            )
            rows = (
                await connection.execute(
                    select(UploadedFile.id, UploadedFile.storage_key).where(
                        UploadedFile.ticket_id.is_(None),
                        UploadedFile.expires_at < datetime.now(UTC),
                    )
                )
            ).all()
            if apply:
                for file_id, key in rows:
                    path = storage_path(root, key)
                    # storage_path validates the resolved path is a direct child of root.
                    path.unlink(missing_ok=True)
                    await connection.execute(
                        delete(UploadedFile).where(
                            UploadedFile.id == file_id, UploadedFile.ticket_id.is_(None)
                        )
                    )
                    removed += 1
            print(
                f"Expired unclaimed uploads: {len(rows)}. Removed: {removed}. "
                f"Mode: {'apply' if apply else 'dry-run'}."
            )
            _ = orgs
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    asyncio.run(run(parser.parse_args().apply))
