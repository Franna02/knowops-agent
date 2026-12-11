"""Run with: python -m app.worker [--once | --prepare-model]."""

import argparse
import asyncio

from app.core.config import Settings
from app.db.session import Database
from app.services.embeddings import Embedder
from app.services.indexing import process_one


async def run(args):
    settings = Settings()
    embedder = Embedder(settings.embedding_cache, local_only=not args.prepare_model)
    # Prepare before claiming a job; failed model setup never poisons the queue.
    await asyncio.to_thread(embedder.encode, ["模型就绪检查"])
    print("Local embedding model ready", flush=True)
    if args.prepare_model:
        return
    database = Database(settings)
    try:
        while True:
            try:
                worked = await process_one(database, settings, embedder)
                if worked:
                    print("One document version processed", flush=True)
            except Exception:
                print("Database unavailable; processing will retry", flush=True)
                worked = False
            if args.once:
                return
            if not worked:
                await asyncio.sleep(3)
    finally:
        await database.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--once", action="store_true")
    group.add_argument("--prepare-model", action="store_true")
    asyncio.run(run(parser.parse_args()))
