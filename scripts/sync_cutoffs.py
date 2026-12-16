"""Fetch the top 0.1% score cutoff of the current season for every region and print a summary.

Usage (from the project root):
    uv run python -m scripts.sync_cutoffs

The same function (sync_season_cutoffs) is called by the background worker every day at 07:00.
It needs at least one synced character: the current season is the newest one we have stored.
"""

import asyncio
import logging
import sys

from app.core.database import SessionLocal, engine
from app.integrations.raider_io import make_client
from app.modules.wow.models import SyncStatus
from app.modules.wow.sync import sync_season_cutoffs


async def run() -> int:
    async with make_client() as client:
        result = await sync_season_cutoffs(SessionLocal, client)

    print(
        f"Run {result.id}: {result.status} "
        f"({result.items_ok}/{result.items_total} ok, {result.items_failed} failed)"
    )
    if result.error:
        print(result.error)
    for failure in result.details:
        print(f"  failed: {failure['cutoff']}: {failure['error']}")
    if result.items_total == 0:
        print("No season is stored yet: sync some characters first.")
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
