"""Report the tracked characters whose data did not arrive from raider.io.

Usage (from the project root):
    uv run python -m scripts.find_gaps
    uv run python -m scripts.find_gaps --days 7

Read-only: it sends no requests and changes nothing, so it is safe while the worker is running.
"""

import argparse
import asyncio
import sys
from datetime import UTC, datetime, timedelta

from app.core.database import SessionLocal, engine
from app.modules.wow.constants import GAP_EXAMPLES_LIMIT, STALE_AFTER_DAYS
from app.modules.wow.game_versions import SYNCABLE_VERSIONS
from app.modules.wow.models import Character
from app.modules.wow.service import CharacterGap, find_character_gaps


def _day(moment: datetime | None) -> str:
    return "never" if moment is None else moment.astimezone(UTC).strftime("%Y-%m-%d")


def _line(character: Character) -> str:
    identity = f"{character.region}/{character.realm_slug}/{character.name}"
    return (
        f"  {identity} (added {_day(character.created_at)}, "
        f"last synced {_day(character.last_synced_at)}, "
        f"missing since {_day(character.missing_since)})"
    )


def _print_gap(title: str, gap: CharacterGap) -> None:
    print(f"\n{title}: {gap.total}")
    for character in gap.examples:
        print(_line(character))
    if gap.total > len(gap.examples):
        print(f"  ... and {gap.total - len(gap.examples)} more")


async def run(days: int) -> int:
    async with SessionLocal() as session:
        gaps = await find_character_gaps(
            session,
            game_versions=[version.value for version in SYNCABLE_VERSIONS],
            stale_before=datetime.now(UTC) - timedelta(days=days),
            examples_limit=GAP_EXAMPLES_LIMIT,
        )
    _print_gap(f"Never attempted, added more than {days} days ago", gaps.never_attempted)
    _print_gap(f"Not synced for more than {days} days (private or failing)", gaps.stale)
    _print_gap("Missing on raider.io", gaps.missing)
    return 0


def _positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


async def main() -> int:
    parser = argparse.ArgumentParser(description="Report characters without fresh data.")
    parser.add_argument(
        "--days",
        type=_positive_int,
        default=STALE_AFTER_DAYS,
        help=f"age after which data counts as stale (default: {STALE_AFTER_DAYS})",
    )
    args = parser.parse_args()
    try:
        return await run(args.days)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
