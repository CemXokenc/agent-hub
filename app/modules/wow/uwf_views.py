"""Ukrainian World First: the guild tables built from the history. Pure functions, no database.

The website and both bots use them, so all of them rank the guilds in the same way. The API gives
the seasons in the order they were imported and, inside a season, the best world rank first; the
place of a guild is its position in its season.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from app.modules.wow.schemas import UwfKillRead


@dataclass(frozen=True)
class GuildPlaces:
    name: str  # the latest spelling of the name
    places: tuple[int, ...]  # the place in every season the guild appeared in


@dataclass(frozen=True)
class MedalRow:
    number: int
    guild_name: str
    gold: int  # how many times the guild finished 1st
    silver: int  # 2nd
    bronze: int  # 3rd


@dataclass(frozen=True)
class StatsRow:
    number: int
    guild_name: str
    best_place: int
    entries: int  # in how many seasons the guild appeared


def guild_places(seasons: Sequence[Sequence[UwfKillRead]]) -> list[GuildPlaces]:
    """For every guild: its latest spelling and its place in each season it appeared in.

    Guilds are told apart by the name without regard to case.
    """
    names: dict[str, str] = {}
    places: dict[str, list[int]] = {}
    for rows in seasons:
        for place, kill in enumerate(rows, start=1):
            key = kill.guild_name.casefold()
            names[key] = kill.guild_name
            places.setdefault(key, []).append(place)
    return [GuildPlaces(names[key], tuple(places[key])) for key in names]


def medal_table(seasons: Sequence[Sequence[UwfKillRead]]) -> list[MedalRow]:
    """Every guild that finished in the top 3 at least once: the most gold first, then silver,
    then bronze, then by name."""
    medals = [
        (guild.name, guild.places.count(1), guild.places.count(2), guild.places.count(3))
        for guild in guild_places(seasons)
    ]
    ranked = sorted(
        (m for m in medals if any(m[1:])),
        key=lambda m: (-m[1], -m[2], -m[3], m[0].casefold()),
    )
    return [MedalRow(number, *medal) for number, medal in enumerate(ranked, start=1)]


def statistics(seasons: Sequence[Sequence[UwfKillRead]]) -> list[StatsRow]:
    """Every guild that appeared: the best place first, then the most entries, then by name."""
    ranked = sorted(
        guild_places(seasons),
        key=lambda g: (min(g.places), -len(g.places), g.name.casefold()),
    )
    return [
        StatsRow(number, guild.name, min(guild.places), len(guild.places))
        for number, guild in enumerate(ranked, start=1)
    ]
