"""Filters of the guild raid ranking. Pure functions: no database."""

from collections.abc import Sequence

from app.modules.wow.raids import RaidDifficulty
from app.modules.wow.schemas import RaidProgressEntryRead


def is_cleared(entry: RaidProgressEntryRead) -> bool:
    """Every boss on mythic. Kills after the end of a season do not count, so for the guild
    ranking this is the Cutting Edge."""
    return entry.difficulty == RaidDifficulty.MYTHIC and entry.bosses_killed == entry.bosses_total


def filter_guilds(
    entries: Sequence[RaidProgressEntryRead],
    *,
    names: Sequence[str] = (),
    cutting_edge: bool = False,
    max_world_rank: int | None = None,
) -> list[tuple[int, RaidProgressEntryRead]]:
    """The matching guilds, each with its place in the WHOLE ranking.

    `entries` is the ranking in its order. Names are compared without regard to case.
    A guild without a world rank never matches `max_world_rank`.
    """
    wanted = {name.casefold() for name in names}
    return [
        (number, entry)
        for number, entry in enumerate(entries, start=1)
        if (not wanted or entry.guild_name.casefold() in wanted)
        and (not cutting_edge or is_cleared(entry))
        and (
            max_world_rank is None
            or (entry.world_rank is not None and 0 < entry.world_rank <= max_world_rank)
        )
    ]
