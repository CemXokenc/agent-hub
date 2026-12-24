"""Fetch the current raid's progress of all tracked guilds once and print a summary.

Usage (from the project root):
    uv run python -m scripts.sync_raid_progress

The same function (sync_raid_progress) is called by the background worker every 20 minutes
during the raid hours. About two requests per tracked guild: do not run it together with the
worker.
"""

import asyncio
import logging
import sys

from app.core.database import SessionLocal, engine
from app.integrations.raider_io import make_client
from app.modules.wow.models import SyncStatus
from app.modules.wow.sync import sync_raid_progress


async def run() -> int:
    async with make_client() as client:
        result = await sync_raid_progress(SessionLocal, client)

    print(
        f"Run {result.id}: {result.status} "
        f"({result.items_ok}/{result.items_total} ok, {result.items_failed} failed)"
    )
    if result.error:
        print(result.error)
    for failure in result.details:
        print(f"  failed: {failure['guild']}: {failure['error']}")
    if result.items_total == 0:
        print("No guild is tracked yet.")
    return 0 if result.status in (SyncStatus.SUCCESS, SyncStatus.PARTIAL) else 1


async def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        return await run()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
