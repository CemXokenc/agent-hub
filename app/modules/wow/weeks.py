"""Game weeks: they start at the weekly reset, which differs between regions."""

from datetime import UTC, datetime, timedelta

from app.modules.wow.constants import WEEKLY_RESETS
from app.modules.wow.regions import Region


def week_start(region: Region, now: datetime) -> datetime:
    """The last weekly reset of the region at or before `now` (timezone-aware), in UTC."""
    weekday, hour = WEEKLY_RESETS[region]
    current = now.astimezone(UTC)
    reset = current.replace(hour=hour, minute=0, second=0, microsecond=0)
    reset -= timedelta(days=(current.weekday() - weekday) % 7)
    # On the reset day before the reset hour, the week still belongs to the previous reset.
    return reset if reset <= current else reset - timedelta(weeks=1)
