"""Show and change the tiers of WoW Forever raids.

Usage:
  uv run python -m scripts.forever_tiers list
  uv run python -m scripts.forever_tiers set-raid "<raid name>" <tier | none>
  uv run python -m scripts.forever_tiers set-slug <tier> <raider.io slug | none>
"""

import argparse
import asyncio

from app.core.database import SessionLocal, engine
from app.modules.wow.constants import FOREVER_FIRST_TIER, RAID_SLUG_MAX_LENGTH
from app.modules.wow.forever import (
    ForeverRaidNotFoundError,
    list_raids,
    list_tiers,
    set_raid_tier,
    set_tier_slug,
)

NONE_WORD = "none"


def tier_number(text: str) -> int:
    number = int(text)
    if number < FOREVER_FIRST_TIER:
        raise argparse.ArgumentTypeError(f"a tier starts at {FOREVER_FIRST_TIER}")
    return number


def optional_tier(text: str) -> int | None:
    return None if text == NONE_WORD else tier_number(text)


def optional_slug(text: str) -> str | None:
    if not text or len(text) > RAID_SLUG_MAX_LENGTH:
        raise argparse.ArgumentTypeError(f"1 to {RAID_SLUG_MAX_LENGTH} characters")
    return None if text == NONE_WORD else text


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    raid = commands.add_parser("set-raid")
    raid.add_argument("name")
    raid.add_argument("tier", type=optional_tier)
    slug = commands.add_parser("set-slug")
    slug.add_argument("tier", type=tier_number)
    slug.add_argument("slug", type=optional_slug)
    return parser


async def show() -> None:
    async with SessionLocal() as session:
        for tier in await list_tiers(session):
            print(f"tier {tier.number}: raider.io slug {tier.raiderio_slug or NONE_WORD}")
        for raid in await list_raids(session):
            print(f"  {raid.name} ({raid.short_name}): tier {raid.tier or NONE_WORD}")


async def main() -> None:
    args = build_parser().parse_args()
    try:
        if args.command == "set-raid":
            async with SessionLocal.begin() as session:
                await set_raid_tier(session, args.name, args.tier)
        elif args.command == "set-slug":
            async with SessionLocal.begin() as session:
                await set_tier_slug(session, args.tier, args.slug)
        await show()
    except ForeverRaidNotFoundError as error:
        raise SystemExit(str(error)) from error
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
