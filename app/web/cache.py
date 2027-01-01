"""The API client of the website: the answers are kept in memory for a short time."""

import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Hashable, Sequence
from typing import Any, cast

from app.clients.api import ApiClient
from app.modules.wow.schemas import (
    ForeverProgressRead,
    GuildRead,
    RaidProgressRead,
    RaidRead,
    RankingRead,
    TournamentRead,
    UwfKillRead,
)


class CachedApi:
    """The same calls as ApiClient (the ones the pages need), with a bounded TTL cache.

    Only good answers are kept: an ApiError goes up and the next visitor asks again. The cache is
    per process. Two visitors who ask at the same moment for something that is not kept both reach
    the API: with a TTL of seconds that is not worth a lock.
    """

    def __init__(
        self,
        api: ApiClient,
        *,
        ttl_seconds: float,
        max_entries: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._api = api
        self._ttl = ttl_seconds
        self._max_entries = max_entries
        self._clock = clock
        self._entries: OrderedDict[Hashable, tuple[float, Any]] = OrderedDict()

    async def _cached[T](self, key: Hashable, call: Callable[[], Awaitable[T]]) -> T:
        now = self._clock()
        hit = self._entries.get(key)
        if hit is not None and hit[0] > now:
            self._entries.move_to_end(key)
            return cast(T, hit[1])
        value = await call()
        self._entries[key] = (self._clock() + self._ttl, value)
        self._entries.move_to_end(key)
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)  # the least recently used
        return value

    async def guilds(self, *, game_version: str, limit: int) -> list[GuildRead]:
        return await self._cached(
            ("guilds", game_version, limit),
            lambda: self._api.guilds(game_version=game_version, limit=limit),
        )

    async def raids(self) -> list[RaidRead]:
        return await self._cached(("raids",), self._api.raids)

    async def forever_progress(self, *, limit: int, tier: int | None = None) -> ForeverProgressRead:
        return await self._cached(
            ("forever_progress", limit, tier),
            lambda: self._api.forever_progress(limit=limit, tier=tier),
        )

    async def raid_progress(self, *, raid: str | None, limit: int) -> RaidProgressRead:
        return await self._cached(
            ("raid_progress", raid, limit), lambda: self._api.raid_progress(raid=raid, limit=limit)
        )

    async def uwf_kills(self, *, game_version: str) -> list[UwfKillRead]:
        return await self._cached(
            ("uwf", game_version), lambda: self._api.uwf_kills(game_version=game_version)
        )

    async def ranking(
        self,
        *,
        guilds: Sequence[str],
        guildless: bool,
        class_names: Sequence[str],
        specs: Sequence[str],
        roles: Sequence[str],
        limit: int,
        offset: int = 0,
    ) -> RankingRead:
        key = (
            "ranking",
            tuple(guilds),
            guildless,
            tuple(class_names),
            tuple(specs),
            tuple(roles),
            limit,
            offset,
        )
        return await self._cached(
            key,
            lambda: self._api.ranking(
                guilds=guilds,
                guildless=guildless,
                class_names=class_names,
                specs=specs,
                roles=roles,
                limit=limit,
                offset=offset,
            ),
        )

    async def tournament(
        self, *, region: str, realm: str, guild: str, tournament_format: str
    ) -> TournamentRead:
        key = ("tournament", region, realm, guild, tournament_format)
        return await self._cached(
            key,
            lambda: self._api.tournament(
                region=region,
                realm=realm,
                guild=guild,
                tournament_format=tournament_format,
            ),
        )
