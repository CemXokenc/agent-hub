"""UWF views: the same placements, champions and statistics as the bots show."""

from typing import Any

from app.modules.wow.schemas import UwfKillRead
from app.web import uwf
from tests.web.helpers import kill


def kills(*rows: dict[str, Any]) -> list[UwfKillRead]:
    return [UwfKillRead.model_validate(row) for row in rows]


def test_seasons_are_grouped_in_the_order_of_the_api_and_shown_newest_first() -> None:
    data = kills(
        kill("A", 1, expansion="Old", season=1),
        kill("B", 1, expansion="New", season=1),
        kill("C", 2, expansion="New", season=1),
    )

    groups = uwf.group_seasons(data)

    assert [len(group) for group in groups] == [1, 2]
    assert [s.expansion for s in uwf.season_views(groups, one_expansion=False)] == ["New", "Old"]


def test_one_expansion_is_shown_with_the_first_season_first() -> None:
    data = kills(kill("A", 1, season=2), kill("B", 1, season=1))

    views = uwf.season_views(uwf.group_seasons(data), one_expansion=True)

    assert [s.season for s in views] == [1, 2]


def test_a_renamed_guild_shows_its_new_name_and_realm() -> None:
    data = kills(kill("Old", 5, renamed_to_name="New", renamed_to_realm_slug="tarren-mill"))

    row = uwf.season_views(uwf.group_seasons(data), one_expansion=False)[0].rows[0]

    assert row.renamed_to == "New, Tarren Mill"


def test_champions_and_statistics_count_places_by_the_latest_spelling() -> None:
    data = kills(
        kill("old name", 1, season=1),
        kill("Second", 2, season=1),
        kill("Old Name", 1, season=2),
        kill("Second", 2, season=2),
    )
    seasons = uwf.group_seasons(data)

    champions = uwf.champions(seasons)
    stats = uwf.statistics(seasons)

    assert [(c.guild_name, c.wins) for c in champions] == [("Old Name", 2)]
    assert [(s.guild_name, s.entries, s.best_place) for s in stats] == [
        ("Old Name", 2, 1),
        ("Second", 2, 2),
    ]


def test_filtering_ignores_case_and_a_season_number() -> None:
    data = kills(
        kill("A", 1, expansion="Midnight", season=1), kill("B", 1, expansion="Old", season=1)
    )

    assert [k.guild_name for k in uwf.filter_kills(data, expansion="MIDNIGHT", season=None)] == [
        "A"
    ]
    assert uwf.filter_kills(data, expansion=None, season=2) == []
