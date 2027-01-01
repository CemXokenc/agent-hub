import pytest

from app.modules.wow.forever import Raid, is_cleared

RAIDS = [Raid(1, "Barrow Deeps", "BD", 9), Raid(2, "Hyjal Summit", "HS", 13)]


@pytest.mark.parametrize(
    ("kills", "expected"), [([9, 13], True), ([9, 12], False), ([0, 13], False)]
)
def test_every_boss_of_every_raid_is_needed(kills: list[int], expected: bool) -> None:
    assert is_cleared(kills, RAIDS) is expected


def test_a_new_raid_takes_the_cup_away_until_it_is_cleared() -> None:
    raids = [*RAIDS, Raid(3, "New Raid", "NR", 8)]

    assert not is_cleared([9, 13, 0], raids)
    assert is_cleared([9, 13, 8], raids)


def test_no_raids_is_not_a_full_clear() -> None:
    assert not is_cleared([], [])
