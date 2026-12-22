"""Ukrainian World First: the results view of the page (seasons, rows, filters).

The medal table and the statistics are in app.modules.wow.uwf_views, shared with the bots.
The API gives seasons in the order they were imported and, inside a season, the best world rank
first. The place of a guild is its position in that season.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from app.modules.wow.schemas import UwfKillRead
from app.modules.wow.uwf_views import kill_url


@dataclass(frozen=True)
class UwfRow:
    place: int
    guild_name: str
    realm_name: str
    progress: str | None
    world_rank: int
    pulls: int | None
    url: str  # the raider.io page under the latest known name and realm
    renamed_to: str | None  # the new name when the guild was renamed afterwards
    renamed_to_realm: str | None


@dataclass(frozen=True)
class UwfSeason:
    expansion: str
    season: int
    boss: str
    rows: tuple[UwfRow, ...]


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
    return UwfRow(
        place=place,
        guild_name=kill.guild_name,
        realm_name=kill.realm_name,
        progress=kill.progress,
        world_rank=kill.world_rank,
        pulls=kill.pulls,
        url=kill_url(kill),
        renamed_to=kill.renamed_to_name,
        renamed_to_realm=kill.renamed_to_realm_name,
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
