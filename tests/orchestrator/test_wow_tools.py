from collections.abc import Callable
from dataclasses import fields
from inspect import signature
from typing import Any, get_args

import pytest

from app.modules.wow.ranking import TournamentFormat
from app.orchestrator.history import tool_arguments
from app.orchestrator.modules import ToolArgumentError
from app.orchestrator.modules.wow import (
    WOW_MODULE,
    GuildsRequest,
    RankRequest,
    TournamentFormatChoice,
    UwfRequest,
    WowRequest,
    wow_guilds,
    wow_rank,
    wow_tournament,
    wow_uwf,
)


@pytest.mark.parametrize("raid", ["nerubar-palace", "Nerub-ar Palace", " NERUB-AR PALACE "])
def test_guilds_accepts_slug_or_name(raid: str) -> None:
    assert wow_guilds(raid) == GuildsRequest("nerubar-palace")


def test_guilds_without_raid_means_the_current_one() -> None:
    assert wow_guilds() == GuildsRequest(None)


def test_guilds_unknown_raid() -> None:
    with pytest.raises(ToolArgumentError, match="Unknown raid"):
        wow_guilds("Karazhan")


def test_rank_values_get_their_canonical_spelling() -> None:
    request = wow_rank(
        guilds=[" Some Guild ", ""],
        include_guildless=True,
        class_names=["mage"],
        specs=["frost"],
        roles=["dps"],
    )
    assert request == RankRequest(("Some Guild",), True, ("Mage",), ("Mage:Frost",), ("dps",))


@pytest.mark.parametrize(
    ("class_names", "specs"),
    [(["Bard"], None), (["Mage"], ["Mage:Holy"]), (["Mage"], ["Holy"]), (None, ["Nothing"])],
)
def test_rank_wrong_class_or_spec(class_names: list[str] | None, specs: list[str] | None) -> None:
    with pytest.raises(ToolArgumentError):
        wow_rank(class_names=class_names, specs=specs)


def test_uwf_blank_expansion_is_no_filter() -> None:
    assert wow_uwf(expansion="  ") == UwfRequest()


def test_tournament_formats_match_the_api() -> None:
    assert set(get_args(TournamentFormatChoice)) == {item.value for item in TournamentFormat}


@pytest.mark.parametrize("number", [0, -5])
def test_a_number_that_makes_no_sense_is_no_filter(number: int) -> None:
    assert wow_guilds(max_world_rank=number, limit=number) == GuildsRequest()
    assert wow_rank(limit=number) == RankRequest()
    assert wow_tournament(limit=number).limit is None


@pytest.mark.parametrize(
    ("filters", "limit", "expected"),
    [
        ({"cutting_edge": True}, 50, None),
        ({"max_world_rank": 1000}, 50, None),
        ({"cutting_edge": True}, 20, 20),
        ({"cutting_edge": True}, 5, 5),
        ({}, 50, 50),
        ({}, 20, None),
    ],
)
def test_guild_limit_that_equals_the_default_is_no_limit(
    filters: dict[str, Any], limit: int, expected: int | None
) -> None:
    assert wow_guilds(**filters, limit=limit).limit == expected


def test_rank_character_spellings_are_cleaned_and_capped() -> None:
    request = wow_rank(character_names=[" A ", "A", "", "B", "C", "D", "E", "F"])

    assert request.character_names == ("A", "B", "C", "D", "E")


def test_uwf_of_one_guild_is_never_the_season_table() -> None:
    assert wow_uwf(guild="X") == UwfRequest(view="stats", guild="X")
    assert wow_uwf(view="champions", guild=" X ") == UwfRequest(view="champions", guild="X")


@pytest.mark.parametrize(
    ("class_names", "specs", "expected"),
    [
        (None, ["unholy"], ("Death Knight:Unholy",)),
        (None, ["Death Knight:Unholy"], ("Death Knight:Unholy",)),
        (None, ["Protection"], ("Paladin:Protection", "Warrior:Protection")),
        (["Mage", "Death Knight"], ["Frost"], ("Death Knight:Frost", "Mage:Frost")),
    ],
)
def test_rank_finds_the_classes_of_the_specs(
    class_names: list[str] | None, specs: list[str], expected: tuple[str, ...]
) -> None:
    request = wow_rank(class_names=class_names, specs=specs)

    assert request.specs == expected
    assert request.class_names == tuple(spec.split(":")[0] for spec in expected)


def test_the_default_number_said_aloud_is_no_limit() -> None:
    assert wow_rank(limit=20) == RankRequest()
    assert wow_guilds(limit=20) == GuildsRequest()
    assert wow_tournament(limit=20).limit is None


def test_as_many_rows_as_classes_is_no_limit_for_the_best_of_every_class() -> None:
    assert wow_rank(best_per_class=True, limit=13).limit is None
    assert wow_rank(best_per_class=True, limit=5).limit == 5
    assert wow_rank(limit=13).limit == 13


@pytest.mark.parametrize("tool", WOW_MODULE.tools)
def test_stored_fields_are_arguments_of_their_tool(tool: Callable[..., WowRequest]) -> None:
    stored = dict.fromkeys((field.name for field in fields(tool())), "set")

    assert set(tool_arguments(stored)) <= set(signature(tool).parameters)


def test_the_winner_is_chosen_among_everybody_found() -> None:
    request = wow_rank(class_names=["Monk"], limit=1, answer="winner")

    assert (request.best_only, request.limit) == (True, None)
    assert wow_rank(best_per_class=True, answer="winner").best_only is False


def test_the_best_of_every_class_of_one_class_is_a_winner() -> None:
    request = wow_rank(class_names=["Monk"], best_per_class=True, answer="list")

    assert (request.best_only, request.best_per_class) == (True, False)


@pytest.mark.parametrize(("best_only", "answer"), [(True, "winner"), (False, "list")])
def test_a_replayed_ranking_call_says_what_answer_it_asked_for(
    best_only: bool, answer: str
) -> None:
    assert tool_arguments({"best_only": best_only}) == {"answer": answer}


@pytest.mark.parametrize("slang", ["ретри", "Ретрі", "ретро", "ретрик", "рпал", "Paladin:ретри"])
def test_ret_paladin_slang_is_understood_as_a_spec(slang: str) -> None:
    request = wow_rank(class_names=["Paladin"], specs=[slang])

    assert request.specs == ("Paladin:Retribution",)


def test_realms_become_slugs() -> None:
    request = wow_rank(realms=["Tarren Mill", " tarren-mill ", "Quel'Thalas", " "])

    assert request == RankRequest(realms=("tarren-mill", "quelthalas"))
