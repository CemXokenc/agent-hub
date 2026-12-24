"""The guilds a ranking can be filtered by, best raid progress first. Pure functions, no database.

The ranking is filtered by guild NAME, so guilds of the same name on different realms are one
option.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from app.modules.wow.raids import LETTER_OF_DIFFICULTY, RaidDifficulty
from app.modules.wow.schemas import GuildRead, RaidProgressEntryRead


@dataclass(frozen=True)
class GuildOption:
    name: str
    realms: tuple[str, ...]  # "Tarren Mill EU"
    progress: str | None  # "5/8 M"; None: no progress in the raid


def progress_text(entry: RaidProgressEntryRead) -> str:
    letter = LETTER_OF_DIFFICULTY[RaidDifficulty(entry.difficulty)]
    return f"{entry.bosses_killed}/{entry.bosses_total} {letter}"


def guild_options(
    guilds: Sequence[GuildRead], ranking: Sequence[RaidProgressEntryRead]
) -> list[GuildOption]:
    """One option per name: the guilds of `ranking` in its order, then the others by name.

    `ranking` is the raid progress list of the API, already sorted; of two guilds with one name
    the better one gives the place and the progress.
    """
    names: dict[str, str] = {}
    realms: dict[str, set[str]] = {}
    for guild in guilds:
        key = guild.name.lower()
        names.setdefault(key, guild.name)
        realms.setdefault(key, set()).add(f"{guild.realm_name} {guild.region.upper()}")

    progress: dict[str, str] = {}
    for entry in ranking:
        key = entry.guild_name.lower()
        names.setdefault(key, entry.guild_name)
        realms.setdefault(key, set()).add(f"{entry.realm_name} {entry.region.upper()}")
        progress.setdefault(key, progress_text(entry))

    others = sorted(key for key in names if key not in progress)
    return [
        GuildOption(name=names[key], realms=tuple(sorted(realms[key])), progress=progress.get(key))
        for key in [*progress, *others]
    ]
