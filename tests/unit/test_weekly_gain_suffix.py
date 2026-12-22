"""How the bots show the weekly gain."""

import pytest

from app.bots.common.helpers import weekly_gain_suffix
from app.modules.wow.schemas import RankedCharacterRead


@pytest.mark.parametrize(
    ("gain", "expected"),
    [(54.2, " (+54.2)"), (-3.0, " (-3.0)"), (0.0, ""), (None, "")],
)
def test_only_a_known_change_is_shown(gain: float | None, expected: str) -> None:
    entry = RankedCharacterRead(
        name="Aaa", region="eu", realm_slug="howling-fjord", class_name="Mage",
        active_spec="Frost", guild_name=None, score=3000, score_all=3000,
        in_top_cutoff=False, weekly_gain=gain,
    )  # fmt: skip

    assert weekly_gain_suffix(entry) == expected
