"""Add WoW Forever guilds from the owner's list and, optionally, from wowhub. Safe to re-run.

Usage (from the project root):
    uv run python -m scripts.import_forever
    uv run python -m scripts.import_forever --wowhub https://wowhub.com.ua/forever
    uv run python -m scripts.import_forever --wowhub saved_page.html
"""

import argparse
import asyncio
import logging
from pathlib import Path

import httpx

from app.core.database import SessionLocal, engine
from app.integrations.constants import RAIDER_IO_FOREVER_BASE_URL, REQUEST_TIMEOUT_SECONDS
from app.integrations.raider_io import make_client
from app.modules.wow.forever_list import merge_entries, parse_owner_list, parse_wowhub
from app.modules.wow.sync import import_forever_guilds

OWNER_LIST = Path(__file__).with_name("forever_guilds.txt")


async def read_page(source: str) -> str:
    if not source.startswith("https://"):
        return await asyncio.to_thread(Path(source).read_text, encoding="utf-8")
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT_SECONDS, follow_redirects=True) as web:
        response = await web.get(source)
        response.raise_for_status()
        return response.text


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--wowhub", help="URL or saved HTML of the wowhub Forever page")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)
    from_wowhub = parse_wowhub(await read_page(args.wowhub)) if args.wowhub else []
    if args.wowhub:
        print(f"wowhub: {len(merge_entries(from_wowhub))} guilds with a raider.io link")
    entries = merge_entries(from_wowhub, parse_owner_list(OWNER_LIST.read_text(encoding="utf-8")))
    try:
        async with make_client(RAIDER_IO_FOREVER_BASE_URL) as client:
            result = await import_forever_guilds(SessionLocal, client, entries)
    finally:
        await engine.dispose()
    print(f"Stored: {len(result.stored)} of {len(entries)}")
    for title, lines in (("Not found", result.not_found), ("Failed", result.failed)):
        if lines:
            print(f"{title} ({len(lines)}):", *lines, sep="\n  ")


if __name__ == "__main__":
    asyncio.run(main())
