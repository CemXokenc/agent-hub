"""Ukrainian World First: turning the history from the API into the three views of the page.

The same rules as the bots: the API gives seasons in the order they were imported and, inside a
season, the best world rank first. The place of a guild is its position in that season.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from app.modules.wow.schemas import UwfKillRead


@dataclass(frozen=True)
class UwfRow:
    place: int
    guild_name: str
    realm_name: str
    progress: str | None
    world_rank: int
    pulls: int | None
    renamed_to: str | None  # "New name, Realm" when the guild was renamed afterwards


@dataclass(frozen=True)
class UwfSeason:
    expansion: str
    season: int
    boss: str
    rows: tuple[UwfRow, ...]


@dataclass(frozen=True)
class ChampionRow:
    number: int
    guild_name: str
    wins: int


@dataclass(frozen=True)
class StatsRow:
    number: int
    guild_name: str
    entries: int
    best_place: int


def filter_kills(
    kills: Sequence[UwfKillRead], *, expansion: str | None, season: int | None
) -> list[UwfKillRead]:
    wanted = expansion.casefold() if expansion else None
    return [
        kill
        for kill in kills
        if (wanted is None or kill.expansion.casefold() == wanted)
        and (season is None or kill.season == season)
    ]


def group_seasons(kills: Sequence[UwfKillRead]) -> list[list[UwfKillRead]]:
    """The kills of each (expansion, season), in the order the API gave them."""
    groups: dict[tuple[str, int], list[UwfKillRead]] = {}
    for kill in kills:
        groups.setdefault((kill.expansion, kill.season), []).append(kill)
    return list(groups.values())


def _row(place: int, kill: UwfKillRead) -> UwfRow:
    renamed = None
    if kill.renamed_to_name:
        renamed = kill.renamed_to_name
        if kill.renamed_to_realm_name:
            renamed += f", {kill.renamed_to_realm_name}"
    return UwfRow(
        place=place,
        guild_name=kill.guild_name,
        realm_name=kill.realm_name,
        progress=kill.progress,
        world_rank=kill.world_rank,
        pulls=kill.pulls,
        renamed_to=renamed,
    )


def season_views(
    seasons: Sequence[Sequence[UwfKillRead]], *, one_expansion: bool
) -> list[UwfSeason]:
    """The seasons to show: of one expansion the first season first, otherwise the newest first."""
    ordered = (
        sorted(seasons, key=lambda rows: rows[0].season)
        if one_expansion
        else list(reversed(seasons))
    )
    return [
        UwfSeason(
            expansion=rows[0].expansion,
            season=rows[0].season,
            boss=rows[0].boss,
            rows=tuple(_row(place, kill) for place, kill in enumerate(rows, start=1)),
        )
        for rows in ordered
    ]


def _placements(seasons: Sequence[Sequence[UwfKillRead]]) -> list[tuple[str, list[int]]]:
    """For every guild: its latest spelling and its place in each season it appeared in."""
    names: dict[str, str] = {}
    places: dict[str, list[int]] = {}
    for rows in seasons:
        for place, kill in enumerate(rows, start=1):
            key = kill.guild_name.casefold()
            names[key] = kill.guild_name
            places.setdefault(key, []).append(place)
    return [(names[key], places[key]) for key in names]


def champions(seasons: Sequence[Sequence[UwfKillRead]]) -> list[ChampionRow]:
    """Guilds that won a season, the most wins first (then the better average place)."""
    winners = sorted(
        (item for item in _placements(seasons) if 1 in item[1]),
        key=lambda item: (-item[1].count(1), sum(item[1]) / len(item[1]), item[0].casefold()),
    )
    return [ChampionRow(n, name, places.count(1)) for n, (name, places) in enumerate(winners, 1)]


def statistics(seasons: Sequence[Sequence[UwfKillRead]]) -> list[StatsRow]:
    """Every guild: in how many seasons it appeared and its best place."""
    ranked = sorted(
        _placements(seasons), key=lambda item: (-len(item[1]), min(item[1]), item[0].casefold())
    )
    return [
        StatsRow(n, name, len(places), min(places)) for n, (name, places) in enumerate(ranked, 1)
    ]
