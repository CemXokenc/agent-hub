"""One-off script: import the old guild list and mark every guild as tracked.

Usage (from the project root):
    uv run python -m scripts.import_guilds path/to/uaguildlist.txt

Safe to re-run: existing guilds are just marked as tracked again.
"""

import argparse
import asyncio
import sys
from pathlib import Path

from app.core.database import SessionLocal, engine
from app.modules.wow.importers import parse_guild_list
from app.modules.wow.service import track_guilds


async def run(path: Path) -> int:
    try:
        # utf-8-sig transparently drops the BOM that Windows editors like to add.
        # Reading a file blocks, so it runs in a thread to keep the event loop free.
        text = await asyncio.to_thread(path.read_text, encoding="utf-8-sig")
        guilds = parse_guild_list(text)
    except (OSError, ValueError) as error:
        print(f"Cannot import {path}: {error}")
        return 1

    # One transaction: either the whole list is imported or nothing is.
    async with SessionLocal.begin() as session:
        count = await track_guilds(session, guilds)
    print(f"Tracked {count} guilds")
    return 0


async def main() -> int:
    parser = argparse.ArgumentParser(description="Import a guild list file and track its guilds")
    parser.add_argument("path", type=Path, help="e.g. uaguildlist.txt")
    args = parser.parse_args()
    try:
        return await run(args.path)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
