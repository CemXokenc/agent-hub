"""Ukrainian World First: the guild tables built from the history. Pure functions, no database.

The website and both bots use them, so all of them rank the guilds in the same way. The API gives
the seasons in the order they were imported and, inside a season, the best world rank first; the
place of a guild is its position in its season.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from app.modules.wow.raider_io_links import guild_url
from app.modules.wow.schemas import UwfKillRead


@dataclass(frozen=True)
class GuildPlaces:
    name: str  # the latest spelling of the name
    places: tuple[int, ...]  # the place in every season the guild appeared in
    url: str  # the raider.io page under the latest known name and realm


@dataclass(frozen=True)
class MedalRow:
    number: int
    guild_name: str
    gold: int  # how many times the guild finished 1st
    silver: int  # 2nd
    bronze: int  # 3rd
    url: str


@dataclass(frozen=True)
class StatsRow:
    number: int
    guild_name: str
    best_place: int
    entries: int  # in how many seasons the guild appeared
    url: str


def kill_url(kill: UwfKillRead) -> str:
    """The page of the guild of a result; a renamed guild is found under its new name."""
    if kill.renamed_to_name is None:
        return guild_url(kill.region, kill.realm_slug, kill.guild_name)
    realm = kill.renamed_to_realm_slug or kill.realm_slug
    return guild_url(kill.region, realm, kill.renamed_to_name)


def guild_places(seasons: Sequence[Sequence[UwfKillRead]]) -> list[GuildPlaces]:
    """For every guild: its latest spelling, the link and its place in each season it appeared in.

    Guilds are told apart by the name without regard to case.
    """
    names: dict[str, str] = {}
    places: dict[str, list[int]] = {}
    urls: dict[str, str] = {}
    for rows in seasons:
        for place, kill in enumerate(rows, start=1):
            key = kill.guild_name.casefold()
            names[key] = kill.guild_name
            urls[key] = kill_url(kill)
            places.setdefault(key, []).append(place)
    return [GuildPlaces(names[key], tuple(places[key]), urls[key]) for key in names]


def medal_table(seasons: Sequence[Sequence[UwfKillRead]]) -> list[MedalRow]:
    """Every guild that finished in the top 3 at least once: the most gold first, then silver,
    then bronze, then by name."""
    ranked = sorted(
        (g for g in guild_places(seasons) if any(place in g.places for place in (1, 2, 3))),
        key=lambda g: (
            -g.places.count(1),
            -g.places.count(2),
            -g.places.count(3),
            g.name.casefold(),
        ),
    )
    return [
        MedalRow(
            number,
            guild.name,
            guild.places.count(1),
            guild.places.count(2),
            guild.places.count(3),
            guild.url,
        )
        for number, guild in enumerate(ranked, start=1)
    ]


def statistics(seasons: Sequence[Sequence[UwfKillRead]]) -> list[StatsRow]:
    """Every guild that appeared: the best place first, then the most entries, then by name."""
    ranked = sorted(
        guild_places(seasons),
        key=lambda g: (min(g.places), -len(g.places), g.name.casefold()),
    )
    return [
        StatsRow(number, guild.name, min(guild.places), len(guild.places), guild.url)
        for number, guild in enumerate(ranked, start=1)
    ]
