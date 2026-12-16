"""Raid progress rules: reading "3/9 H" and deciding what to show about the pulls."""

import pytest

from app.modules.wow.raids import (
    CURRENT_RAID,
    RAIDS,
    RaidDifficulty,
    find_raid,
    parse_summary,
    summarize_attempts,
)


@pytest.mark.parametrize(
    ("summary", "expected"),
    [
        ("3/9 H", (3, 9, RaidDifficulty.HEROIC)),
        (" 8/8 M ", (8, 8, RaidDifficulty.MYTHIC)),
        ("0/9 N", (0, 9, RaidDifficulty.NORMAL)),
        ("0/0 N", None),  # raider.io's "nothing" is not a progress
        ("9/8 H", None),
        ("3/9", None),
        ("3/9 X", None),
        ("", None),
    ],
)
def test_parse_summary(summary: str, expected: tuple[int, int, RaidDifficulty] | None) -> None:
    assert parse_summary(summary) == expected


@pytest.mark.parametrize(
    ("percents", "all_killed", "expected"),
    [
        ([40.5, 12.0, 30.0], False, (3, 12.0)),  # the boss is alive: the best pull counts
        ([40.5, None, 30.0], False, (3, 30.0)),  # a pull without a figure still is a pull
        ([20.0, 0.0], False, (2, None)),  # the boss died on the last pull: no percent to show
        ([20.0, 5.0], True, (2, None)),  # all bosses are dead: nothing is being progressed
        ([None, None], False, (2, None)),
        ([], False, (None, None)),  # no pulls at all
    ],
)
def test_summarize_attempts(
    percents: list[float | None], all_killed: bool, expected: tuple[int | None, float | None]
) -> None:
    assert summarize_attempts(percents, all_killed=all_killed) == expected


def test_raids_are_found_by_slug_and_the_newest_is_current() -> None:
    assert find_raid(" The-Venomous-Abyss ") is RAIDS[-1] is CURRENT_RAID
    assert find_raid("nothing") is None
    assert len({raid.slug for raid in RAIDS}) == len(RAIDS)
