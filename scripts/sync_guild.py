"""One-off script: fetch a guild and its members from raider.io and store them in the database.

Usage (from the project root):
    uv run python -m scripts.sync_guild eu hellscream Grim

This is the seed of the future parser. Later a worker will run the same logic for all guilds.
"""

import argparse
import asyncio
import sys

from app.core.database import SessionLocal, engine
from app.integrations.raider_io import GuildNotFoundError, RaiderIoError, make_client
from app.modules.wow.sync import sync_guild


async def run(region: str, realm: str, name: str) -> int:
    # SessionLocal.begin() opens a session AND a transaction: commit on a clean exit from the
    # block, rollback on an exception. So the guild and all of its characters are saved
    # together or not at all.
    try:
        async with make_client() as client, SessionLocal.begin() as session:
            result = await sync_guild(session, client, region=region, realm=realm, name=name)
    except GuildNotFoundError:
        print("Guild not found on raider.io")
        return 1
    except RaiderIoError as error:
        print(f"raider.io error: {error}")
        return 1

    guild = result.guild
    print(
        f"Saved: [{guild.id}] {guild.region}/{guild.realm_slug}/{guild.name} "
        f"with {result.characters_saved} characters"
    )
    return 0


async def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch a guild from raider.io and store it")
    parser.add_argument("region", help="e.g. eu")
    parser.add_argument("realm", help="e.g. hellscream or 'tarren mill'")
    parser.add_argument("name", help="guild name (quote it if it contains spaces)")
    args = parser.parse_args()
    try:
        return await run(args.region, args.realm, args.name)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
