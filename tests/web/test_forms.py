"""Reading the query strings: a wrong value becomes a sentence and a default, never an error."""

import pytest
from starlette.datastructures import QueryParams

from app.modules.wow.rank_filters import RankFilter
from app.web.forms import (
    parse_guild_page,
    parse_guild_search,
    parse_rank_query,
    parse_tournament_query,
    parse_uwf_query,
)


def test_the_rank_query_has_the_defaults_of_the_bots() -> None:
    query = parse_rank_query(QueryParams())

    assert query.page == 1
    assert query.filters == RankFilter()
    assert query.guilds_text == "all"
    assert query.guild_names == ()
    assert not query.guildless
    assert query.errors == ()


def test_the_guilds_field_understands_all_none_and_names() -> None:
    query = parse_rank_query(QueryParams({"guilds": " Alpha , none,ALL, Бета "}))

    assert query.guild_names == ("Alpha", "Бета")
    assert query.guildless


def test_the_boxes_of_the_guild_list_and_a_list_with_commas_are_read_alike() -> None:
    boxes = parse_rank_query(QueryParams("guilds=Alpha&guilds=none&guilds=Бета"))
    link = parse_rank_query(QueryParams({"guilds": boxes.guilds_text}))

    assert boxes.guilds_text == "Alpha,none,Бета"
    assert boxes.guild_names == link.guild_names == ("Alpha", "Бета")
    assert boxes.guildless and link.guildless


def test_too_many_or_too_long_guild_names_are_an_error() -> None:
    many = parse_rank_query(QueryParams({"guilds": ",".join(f"G{n}" for n in range(11))}))
    long = parse_rank_query(QueryParams({"guilds": "x" * 101}))

    assert many.errors == ("At most 10 guilds at once.",)
    assert long.errors == ("A guild name is at most 100 characters long.",)


def test_the_class_and_the_spec_are_written_as_the_api_spells_them() -> None:
    query = parse_rank_query(QueryParams({"class": "death KNIGHT", "spec": " blood "}))

    assert query.filters.class_names == ("Death Knight",)
    assert query.filters.specs == (("Death Knight", "Blood"),)
    assert query.errors == ()


def test_a_wrong_tournament_query_falls_back_to_the_default() -> None:
    assert parse_tournament_query({"format": "x"}) == "three_roles"
    assert parse_tournament_query({"format": "four_roles"}) == "four_roles"


@pytest.mark.parametrize("text", ["0", "-1", "abc", "99999", "²"])
def test_a_wrong_page_is_the_first_page(text: str) -> None:
    assert parse_rank_query(QueryParams({"page": text})).page == 1


def test_the_uwf_query_ignores_what_it_does_not_know() -> None:
    assert parse_uwf_query({"view": "x", "season": "-1"}) == ("results", None, None)
    assert parse_uwf_query({"view": "stats", "expansion": " Midnight ", "season": "2"}) == (
        "stats",
        "Midnight",
        2,
    )


def test_the_search_text_is_cut_to_a_sane_length() -> None:
    assert parse_guild_search({"q": " " + "a" * 500}) == "a" * 100
    assert parse_guild_search({}) == ""


def test_the_guild_page_is_a_positive_number_and_all_is_only_one() -> None:
    assert parse_guild_page({}) == (1, False)
    assert parse_guild_page({"page": "3", "all": "1"}) == (3, True)
    assert parse_guild_page({"page": "0"}) == (1, False)
    assert parse_guild_page({"page": "-2", "all": "yes"}) == (1, False)
    assert parse_guild_page({"page": "9" * 50}) == (1, False)


def test_several_boxes_are_read_in_one_fixed_order_without_repeats() -> None:
    query = parse_rank_query(
        QueryParams("class=Warrior&class=Mage&class=mage&spec=Warrior:Arms&role=dps&role=tank")
    )

    assert query.filters.class_names == ("Mage", "Warrior")
    assert query.filters.specs == (("Warrior", "Arms"),)
    assert query.filters.roles == ("dps",)  # Mage and Arms: there is no tank to offer
    assert query.errors == ()


def test_a_spec_of_an_unchecked_class_is_dropped() -> None:
    query = parse_rank_query(QueryParams("class=Mage&spec=Warrior:Arms"))

    assert (query.filters.specs, query.errors) == ((), ())
