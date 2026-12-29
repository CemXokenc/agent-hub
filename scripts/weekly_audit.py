"""Write the audit report of one week of the assistant (the worker does it every Monday).

Usage (from the project root):
    uv run python -m scripts.weekly_audit                    # the previous week
    uv run python -m scripts.weekly_audit --week 2026-12-30  # the week of this day
"""

import argparse
import asyncio
from datetime import date

from app.core.config import settings
from app.core.database import SessionLocal, engine
from app.modules.assistant.report import previous_week, week_of, write_report


async def main() -> None:
    parser = argparse.ArgumentParser(description="Weekly audit of the assistant")
    parser.add_argument(
        "--week", type=date.fromisoformat, help="any day of the week, YYYY-MM-DD (default: last)"
    )
    args = parser.parse_args()
    week = week_of(args.week) if args.week else previous_week(date.today())
    try:
        print(await write_report(SessionLocal, settings.reports_dir, week))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
