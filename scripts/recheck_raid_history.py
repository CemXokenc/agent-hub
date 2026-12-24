"""Bring the stored results of finished raids to the current rules, keeping manual corrections.

Usage (from the project root):
    uv run python -m scripts.recheck_raid_history            # dry run: only shows the changes
    uv run python -m scripts.recheck_raid_history --apply    # writes them

Make a backup before `--apply`. Do not run it together with the worker.
"""

import argparse
import asyncio
import logging
import sys
from collections import Counter

from app.core.database import SessionLocal, engine
from app.integrations.raider_io import make_client
from app.modules.wow.models import SyncStatus
from app.modules.wow.sync import RecheckAction, recheck_raid_history


async def run(*, apply: bool) -> int:
    async with make_client() as client:
        result, changes = await recheck_raid_history(SessionLocal, client, apply=apply)

    for change in sorted(changes, key=lambda c: (c.action, c.raid_slug, c.guild)):
        print(
            f"{change.action.upper():6} {change.raid_slug} {change.guild}: "
            f"{change.stored} -> {change.expected}"
        )
    counts = Counter(change.action for change in changes)
    print(", ".join(f"{action}: {counts[action]}" for action in RecheckAction))
    print(
        f"Run {result.id}: {result.status} "
        f"({result.items_ok}/{result.items_total} ok, {result.items_failed} failed)"
    )
    if result.error:
        print(result.error)
    for failure in result.details:
        print(f"  failed: {failure['guild']}: {failure['error']}")
    if not apply:
        print("Dry run: nothing was changed. Run with --apply to write.")
    return 0 if result.status in (SyncStatus.SUCCESS, SyncStatus.PARTIAL) else 1


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="write the changes")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    try:
        return await run(apply=args.apply)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
