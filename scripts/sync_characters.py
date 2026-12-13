"""Sync the next batch of characters from raider.io (scores and guild link).

Usage (from the project root):
    uv run python -m scripts.sync_characters --limit 500

About 95 characters per minute. Do not run it at the same time as sync_all: each process has
its own request budget, so together they would exceed the raider.io limit.
"""

import argparse
import asyncio
import logging
import sys

from app.core.database import SessionLocal, engine
from app.integrations.raider_io import make_client
from app.modules.wow.models import SyncStatus
from app.modules.wow.sync import sync_characters


async def run(limit: int, max_failures: int) -> int:
    async with make_client() as client:
        result = await sync_characters(
            SessionLocal, client, limit=limit, max_consecutive_failures=max_failures
        )

    print(
        f"Run {result.id}: {result.status} "
        f"({result.items_ok}/{result.items_total} ok, {result.items_failed} failed)"
    )
    if result.error:
        print(result.error)
    for failure in result.details:
        print(f"  failed: {failure['character']}: {failure['error']}")
    # A partial run is still useful data; only a fully failed run is an error for the shell.
    return 0 if result.status in (SyncStatus.SUCCESS, SyncStatus.PARTIAL) else 1


async def main() -> int:
    parser = argparse.ArgumentParser(description="Sync characters from raider.io")
    parser.add_argument("--limit", type=int, default=500, help="batch size (default: 500)")
    parser.add_argument(
        "--max-failures",
        type=int,
        default=10,
        help="abort after this many failures in a row (default: 10)",
    )
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("--limit must be positive")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    # httpx logs one INFO line per request, which drowns our own messages.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        return await run(args.limit, args.max_failures)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
