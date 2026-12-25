"""Autocomplete of the `guilds` option of /rank: suggestions for the last name of the line.

The order of the guilds is the one of the website (app/modules/wow/guild_options.py).
"""

import time
from collections.abc import Callable, Sequence

from app.bots.common.constants import GUILDS_MAX_LIMIT, NO_GUILD_WORD
from app.bots.discord_bot.constants import (
    AUTOCOMPLETE_LIMIT,
    CHOICE_MAX_LENGTH,
    GUILD_OPTIONS_TTL_SECONDS,
)
from app.clients.api import ApiClient
from app.modules.wow.game_versions import DEFAULT_VERSION
from app.modules.wow.guild_options import GuildOption, guild_options


class GuildOptionsCache:
    """The guild list, kept for a short time.

    Discord asks for suggestions while the user types and waits only 3 seconds for them, so the
    API must not be asked every time. A failed request is not kept.
    """

    def __init__(
        self,
        api: ApiClient,
        *,
        ttl_seconds: float = GUILD_OPTIONS_TTL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._api = api
        self._ttl = ttl_seconds
        self._clock = clock
        self._options: list[GuildOption] = []
        self._expires_at: float | None = None

    async def get(self) -> list[GuildOption]:
        """Raises ApiError when the list has to be asked for and the API does not answer."""
        if self._expires_at is None or self._clock() >= self._expires_at:
            guilds = await self._api.guilds(
                game_version=DEFAULT_VERSION.value, limit=GUILDS_MAX_LIMIT
            )
            # None: the current raid
            ranking = await self._api.raid_progress(raid=None, limit=GUILDS_MAX_LIMIT)
            self._options = guild_options(guilds, ranking.entries)
            self._expires_at = self._clock() + self._ttl
        return self._options


def guild_suggestions(current: str, options: Sequence[GuildOption]) -> list[str]:
    """Whole values of the option: the names already typed plus one matching the last part.

    A choice replaces the whole text of the option, so every suggestion repeats the earlier
    names. One that would be longer than Discord allows is left out.
    """
    head, _, tail = current.rpartition(",")
    chosen = [name.strip() for name in head.split(",") if name.strip()]
    taken = {name.casefold() for name in chosen}
    search = tail.strip().casefold()

    values: list[str] = []
    for name in [NO_GUILD_WORD, *(option.name for option in options)]:
        if name.casefold() in taken or search not in name.casefold():
            continue
        value = ", ".join([*chosen, name])
        if len(value) <= CHOICE_MAX_LENGTH:
            values.append(value)
    return values[:AUTOCOMPLETE_LIMIT]
