"""One-off script: import the old list of extra characters (addCharacters.txt).

Usage (from the project root):
    uv run python -m scripts.import_characters path/to/addCharacters.txt

Safe to re-run, and safe next to guild syncing: a character that is already in the database
(for example because it was found in a guild roster) is left exactly as it is, including its
guild. Only characters that are really new are added, as guildless. Nothing is duplicated.

The characters are not checked on raider.io here (that would be one request each); their
class, spec, canonical spelling and guild are filled in by the character sync later.
"""

import argparse
import asyncio
import sys
from pathlib import Path

from app.core.database import SessionLocal, engine
from app.modules.wow.game_versions import DEFAULT_VERSION
from app.modules.wow.importers import parse_character_list
from app.modules.wow.service import ensure_characters


async def run(path: Path, game_version: str) -> int:
    try:
        # Reading a file blocks, so it runs in a thread to keep the event loop free.
        text = await asyncio.to_thread(path.read_text, encoding="utf-8-sig")
        characters = parse_character_list(text, game_version=game_version)
    except (OSError, ValueError) as error:
        print(f"Cannot import {path}: {error}")
        return 1

    async with SessionLocal.begin() as session:
        result = await ensure_characters(session, characters)

    print(f"Lines with characters: {len(characters)}")
    print(f"  added as new:                {result.created}")
    print(f"  already in the database:     {result.existing} (left untouched, guilds kept)")
    print(f"  repeated inside the file:    {result.duplicates_in_input}")
    return 0


async def main() -> int:
    parser = argparse.ArgumentParser(description="Import a list of extra characters")
    parser.add_argument("path", type=Path, help="e.g. addCharacters.txt")
    parser.add_argument(
        "--version", default=DEFAULT_VERSION.value, help="game version (default: retail)"
    )
    args = parser.parse_args()
    try:
        return await run(args.path, args.version)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
