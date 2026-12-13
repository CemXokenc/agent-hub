"""Add a guild: check it on raider.io, store it, track it and fetch its members.

Usage (from the project root):
    uv run python -m scripts.add_guild eu hellscream Grim
    uv run python -m scripts.add_guild eu "tarren mill" "wrong tactics folks"

The guild name may be typed in any capitalization: the canonical spelling from raider.io
is stored, and a guild that already exists is never duplicated.

This is what the agent's "add guild" tool will call later (through the API).
"""

import argparse
import asyncio
import sys

from app.core.database import SessionLocal, engine
from app.integrations.raider_io import GuildNotFoundError, RaiderIoError, make_client
from app.modules.wow.game_versions import DEFAULT_VERSION, UnsupportedGameVersionError
from app.modules.wow.regions import UnsupportedRegionError
from app.modules.wow.sync import sync_guild


async def run(region: str, realm: str, name: str, game_version: str) -> int:
    # SessionLocal.begin() opens a session AND a transaction: commit on a clean exit from the
    # block, rollback on an exception. So the guild and all of its characters are saved
    # together or not at all.
    try:
        async with make_client() as client, SessionLocal.begin() as session:
            result = await sync_guild(
                session,
                client,
                region=region,
                realm=realm,
                name=name,
                game_version=game_version,
                track=True,
            )
    except GuildNotFoundError:
        print("Guild not found on raider.io")
        return 1
    except (RaiderIoError, UnsupportedGameVersionError, UnsupportedRegionError) as error:
        print(f"Cannot add the guild: {error}")
        return 1

    guild = result.guild
    print(
        f"Tracked: [{guild.id}] {guild.game_version}/{guild.region}/{guild.realm_slug}/"
        f"{guild.name} with {result.characters_saved} characters"
    )
    return 0


async def main() -> int:
    parser = argparse.ArgumentParser(description="Add and track a guild")
    parser.add_argument("region", help="e.g. eu")
    parser.add_argument("realm", help="e.g. hellscream or 'tarren mill'")
    parser.add_argument("name", help="guild name (quote it if it contains spaces)")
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
