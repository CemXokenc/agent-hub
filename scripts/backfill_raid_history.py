"""Load the results of finished raids for all tracked guilds, once.

Usage (from the project root):
    uv run python -m scripts.backfill_raid_history

Only the kills made before the end of the raid's season count. Existing rows are never changed,
so manual corrections stay, and a second run only fills what is missing (new guilds, failures).
One to a few requests per guild and raid: do not run it together with the worker.
"""

import asyncio
import logging
import sys

from app.core.database import SessionLocal, engine
from app.integrations.raider_io import make_client
from app.modules.wow.models import SyncStatus
from app.modules.wow.sync import backfill_raid_history


async def run() -> int:
    async with make_client() as client:
        result = await backfill_raid_history(SessionLocal, client)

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
