"""The UWF tables shared by the website and the bots: medals and statistics."""

from typing import Any

from app.modules.wow.schemas import UwfKillRead
from app.modules.wow.uwf_views import guild_places, medal_table, statistics


def season(*guilds: str) -> list[UwfKillRead]:
    """One season: the guilds in the order the API gives them (the best world rank first)."""
    rows: list[dict[str, Any]] = [
        {
            "id": 1,
            "game_version": "retail",
            "expansion": "Midnight",
            "season": 1,
            "boss": "Boss",
            "region": "eu",
            "realm_slug": "hellscream",
            "guild_name": name,
            "world_rank": rank,
            "pulls": None,
            "progress": None,
            "renamed_to_name": None,
            "renamed_to_realm_slug": None,
        }
        for rank, name in enumerate(guilds, start=1)
    ]
    return [UwfKillRead.model_validate(row) for row in rows]


def test_places_are_counted_by_the_latest_spelling_of_the_name() -> None:
    seasons = [season("old name", "B"), season("Old Name", "B")]

    [first, second] = guild_places(seasons)

    assert (first.name, first.places) == ("Old Name", (1, 1))
    assert (second.name, second.places) == ("B", (2, 2))


def test_the_medal_table_lists_every_guild_with_a_top_three_place() -> None:
    seasons = [season("A", "B", "C", "D"), season("B", "A", "D", "C")]

    table = medal_table(seasons)

    assert [(r.number, r.guild_name, r.gold, r.silver, r.bronze) for r in table] == [
        (1, "A", 1, 1, 0),
        (2, "B", 1, 1, 0),
        (3, "C", 0, 0, 1),
        (4, "D", 0, 0, 1),
    ]  # equal medals: by the name; D finished 4th and 3rd, so it has a bronze and is listed


def test_a_guild_that_was_never_in_the_top_three_is_not_a_medalist() -> None:
    seasons = [season("A", "B", "C", "Fourth")]

    assert [r.guild_name for r in medal_table(seasons)] == ["A", "B", "C"]


def test_gold_counts_before_silver_and_silver_before_bronze() -> None:
    seasons = [
        season("Gold", "Silver", "Bronze"),
        season("Silver", "Bronze", "Gold"),
        season("Bronze", "Gold", "Silver"),
        season("Gold", "Bronze", "Silver"),
    ]

    table = medal_table(seasons)

    # Places: Gold 1,3,2,1; Silver 2,1,3,3; Bronze 3,2,1,2.
    assert [(r.guild_name, r.gold, r.silver, r.bronze) for r in table] == [
        ("Gold", 2, 1, 1),  # the most gold
        ("Bronze", 1, 2, 1),  # one gold like Silver, but more silver
        ("Silver", 1, 1, 2),
    ]


def test_statistics_put_the_best_place_first_then_the_most_entries_then_the_name() -> None:
    seasons = [
        season("X", "Z", "Y"),
        season("Y", "W", "Z"),
        season("Q", "W"),
    ]

    rows = statistics(seasons)

    # Places: X 1; Z 2,3; Y 3,1; W 2,2; Q 1.
    assert [(r.number, r.guild_name, r.best_place, r.entries) for r in rows] == [
        (1, "Y", 1, 2),  # best place 1, and the most entries of those
        (2, "Q", 1, 1),  # best place 1 and one entry: Q before X by the name
        (3, "X", 1, 1),
        (4, "W", 2, 2),  # best place 2 and two entries: W before Z by the name
        (5, "Z", 2, 2),
    ]


def test_a_renamed_guild_is_linked_under_its_new_name_and_realm() -> None:
    [kill] = season("Old")
    renamed = kill.model_copy(
        update={"renamed_to_name": "New", "renamed_to_realm_slug": "tarren-mill"}
    )

    [guild] = guild_places([[renamed]])

    assert (guild.name, guild.url) == ("Old", "https://raider.io/guilds/eu/tarren-mill/New")
