"""Add one character (with or without a guild): check it on raider.io and store it.

Usage (from the project root):
    uv run python -m scripts.add_character eu "tarren mill" Mdsl

The character is looked up on raider.io, so the name and realm may be typed in any
capitalization. A character that already exists is refreshed, never duplicated.

This is what the agent's "add character" tool will call later (through the API).
"""

import argparse
import asyncio
import sys

from app.core.database import SessionLocal, engine
from app.integrations.raider_io import CharacterNotFoundError, RaiderIoError, make_client
from app.modules.wow.game_versions import DEFAULT_VERSION, UnsupportedGameVersionError
from app.modules.wow.regions import UnsupportedRegionError
from app.modules.wow.sync import add_character


async def run(region: str, realm: str, name: str, game_version: str) -> int:
    try:
        async with make_client() as client, SessionLocal.begin() as session:
            result = await add_character(
                session, client, region=region, realm=realm, name=name, game_version=game_version
            )
    except CharacterNotFoundError:
        print("Character not found on raider.io")
        return 1
    except (RaiderIoError, UnsupportedGameVersionError, UnsupportedRegionError) as error:
        print(f"Cannot add the character: {error}")
        return 1

    character = result.character
    verb = "Added" if result.created else "Already known, refreshed"
    if result.guild is not None:
        guild_info = f"guild: {result.guild.name}"
    elif result.guild_name is not None:
        guild_info = f"guild: {result.guild_name} (not in our guild list, so not linked)"
    else:
        guild_info = "no guild"
    print(
        f"{verb}: [{character.id}] {character.region}/{character.realm_slug}/{character.name} "
        f"({character.class_name}, {character.active_spec}), {guild_info}"
    )
    return 0


async def main() -> int:
    parser = argparse.ArgumentParser(description="Add a character")
    parser.add_argument("region", help="e.g. eu")
    parser.add_argument("realm", help="e.g. hellscream or 'tarren mill'")
    parser.add_argument("name", help="character name")
    parser.add_argument(
        "--version", default=DEFAULT_VERSION.value, help="game version (default: retail)"
    )
    args = parser.parse_args()
    try:
        return await run(args.region, args.realm, args.name, args.version)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
