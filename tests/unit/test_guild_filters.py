from typing import Any

from app.modules.wow.guild_filters import filter_guilds
from app.modules.wow.schemas import RaidProgressEntryRead


def entry(name: str, **fields: Any) -> RaidProgressEntryRead:
    values: dict[str, Any] = {
        "guild_name": name,
        "region": "eu",
        "realm_slug": "howling-fjord",
        "difficulty": "mythic",
        "bosses_killed": 8,
        "bosses_total": 8,
        "world_rank": 500,
        "pulls": None,
        "best_percent": None,
        **fields,
    }
    return RaidProgressEntryRead.model_validate(values)


ENTRIES = (
    entry("First"),
    entry("Second", bosses_killed=7, world_rank=1000),
    entry("Third", difficulty="heroic", world_rank=None),
)


def places(**filters: Any) -> list[tuple[int, str]]:
    return [(number, item.guild_name) for number, item in filter_guilds(ENTRIES, **filters)]


def test_without_filters_everybody_is_kept() -> None:
    assert places() == [(1, "First"), (2, "Second"), (3, "Third")]


def test_a_guild_keeps_its_place_in_the_whole_ranking() -> None:
    assert places(names=["second"]) == [(2, "Second")]


def test_cutting_edge_is_every_boss_on_mythic() -> None:
    assert places(cutting_edge=True) == [(1, "First")]


def test_world_rank_includes_the_border_and_skips_unranked() -> None:
    assert places(max_world_rank=1000) == [(1, "First"), (2, "Second")]
    assert places(max_world_rank=999) == [(1, "First")]
