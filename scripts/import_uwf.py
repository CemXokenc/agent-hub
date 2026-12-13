"""Import the old bot's uwf.txt. Safe to repeat: stored results are never changed.

Usage (from the project root):
    uv run python -m scripts.import_uwf path/to/uwf.txt
"""

import argparse
import asyncio
import sys
from pathlib import Path

from app.core.database import SessionLocal, engine
from app.modules.wow.importers import parse_uwf
from app.modules.wow.uwf import import_kills


async def main() -> int:
    parser = argparse.ArgumentParser(description="Import UWF history from a text file")
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    try:
        kills = parse_uwf(args.path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:  # UnicodeDecodeError is a ValueError
        print(f"Cannot read {args.path}: {error}")
        return 1
    try:
        async with SessionLocal.begin() as session:
            added = await import_kills(session, kills)
    finally:
        await engine.dispose()
    print(f"Parsed {len(kills)} results: {added} added, {len(kills) - added} already stored")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
