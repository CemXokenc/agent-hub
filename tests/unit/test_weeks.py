"""The start of a game week in each region."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.modules.wow.regions import Region
from app.modules.wow.weeks import week_start


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=UTC)


@pytest.mark.parametrize(
    ("region", "now", "expected"),
    [
        # 2026-12-22 is a Tuesday.
        (Region.EU, at(22, 12), at(16, 4)),
        (Region.EU, at(23, 3, 59), at(16, 4)),
        (Region.EU, at(23, 4), at(23, 4)),
        (Region.US, at(22, 14, 59), at(15, 15)),
        (Region.US, at(22, 15), at(22, 15)),
        (Region.US, at(28, 0), at(22, 15)),
    ],
)
def test_the_week_starts_at_the_last_reset(
    region: Region, now: datetime, expected: datetime
) -> None:
    assert week_start(region, now) == expected


def test_the_local_timezone_of_now_does_not_matter() -> None:
    # 05:00 in Kyiv (UTC+2) on Wednesday is 03:00 UTC: the EU reset has not happened yet.
    now = datetime(2026, 12, 23, 5, tzinfo=timezone(timedelta(hours=2)))

    assert week_start(Region.EU, now) == datetime(2026, 12, 16, 4, tzinfo=UTC)
