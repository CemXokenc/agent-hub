"""Sync every tracked guild from raider.io and print a summary.

Usage (from the project root):
    uv run python -m scripts.sync_all

The same function (sync_tracked_guilds) will be called by the background worker later.
"""

import argparse
import asyncio
import logging
import sys

from app.core.database import SessionLocal, engine
from app.integrations.raider_io import make_client
from app.modules.wow.constants import MAX_CONSECUTIVE_FAILURES
from app.modules.wow.models import SyncStatus
from app.modules.wow.sync import sync_tracked_guilds


async def run(max_failures: int) -> int:
    async with make_client() as client:
        result = await sync_tracked_guilds(
            SessionLocal, client, max_consecutive_failures=max_failures
        )

    print(
        f"Run {result.id}: {result.status} "
        f"({result.items_ok}/{result.items_total} ok, {result.items_failed} failed)"
    )
    if result.error:
        print(result.error)
    for failure in result.details:
        print(f"  failed: {failure['guild']}: {failure['error']}")
    # A partial run is still useful data; only a fully failed run is an error for the shell.
    return 0 if result.status in (SyncStatus.SUCCESS, SyncStatus.PARTIAL) else 1


async def main() -> int:
    parser = argparse.ArgumentParser(description="Sync all tracked guilds from raider.io")
    parser.add_argument(
        "--max-failures",
        type=int,
        default=MAX_CONSECUTIVE_FAILURES,
        help=f"abort after this many failed guilds in a row (default: {MAX_CONSECUTIVE_FAILURES})",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    # httpx logs one INFO line per request; with ~100 guilds that drowns our own messages.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        return await run(args.max_failures)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
