"""Client of our own REST API. A bot or the website gets all its data through this module."""

from collections.abc import Sequence
from typing import Any

import httpx
from pydantic import TypeAdapter, ValidationError

from app.clients.constants import (
    FOREVER_PROGRESS_PATH,
    GUILDS_PATH,
    RAID_PROGRESS_PATH,
    RAIDS_PATH,
    RANKING_PATH,
    TOURNAMENT_PATH,
    UWF_PATH,
)
from app.modules.wow.schemas import (
    ForeverProgressRead,
    GuildRead,
    RaidProgressRead,
    RaidRead,
    RankingRead,
    TournamentRead,
    UwfKillRead,
)

_guilds = TypeAdapter(list[GuildRead])
_raids = TypeAdapter(list[RaidRead])
_forever_progress = TypeAdapter(ForeverProgressRead)
_raid_progress = TypeAdapter(RaidProgressRead)
_kills = TypeAdapter(list[UwfKillRead])
_ranking = TypeAdapter(RankingRead)
_tournament = TypeAdapter(TournamentRead)


class ApiError(Exception):
    """The API is unreachable or gave an answer we cannot use.

    When the API did answer with an error status, `status_code` is that status and `detail` is
    its `detail` text if there was one (the API explains a 404 or a 422 in words).
    """

    def __init__(
        self, message: str, *, status_code: int | None = None, detail: str | None = None
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.detail = detail


def _detail_of(response: httpx.Response) -> str | None:
    """The `detail` of an error answer, when it is a sentence (not a list of field errors)."""
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):  # the body is not JSON, or not an object
        return None
    return detail if isinstance(detail, str) else None


class ApiClient:
    def __init__(self, client: httpx.AsyncClient) -> None:
        # The client is passed in (with base_url set), so tests can fake the transport.
        self._client = client

    async def _get(self, path: str, params: dict[str, Any]) -> Any:
        try:
            response = await self._client.get(path, params=params)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as error:  # must come before httpx.HTTPError
            raise ApiError(
                f"GET {path} failed: {error!r}",
                status_code=error.response.status_code,
                detail=_detail_of(error.response),
            ) from error
        except (httpx.HTTPError, ValueError) as error:  # ValueError: the body is not JSON
            raise ApiError(f"GET {path} failed: {error!r}") from error

    async def guilds(self, *, game_version: str, limit: int) -> list[GuildRead]:
        payload = await self._get(GUILDS_PATH, {"game_version": game_version, "limit": limit})
        try:
            return _guilds.validate_python(payload)
        except ValidationError as error:
            raise ApiError(f"Unexpected response format of {GUILDS_PATH}") from error

    async def uwf_kills(self, *, game_version: str) -> list[UwfKillRead]:
        """The whole UWF history, seasons in chronological order."""
        payload = await self._get(UWF_PATH, {"game_version": game_version})
        try:
            return _kills.validate_python(payload)
        except ValidationError as error:
            raise ApiError(f"Unexpected response format of {UWF_PATH}") from error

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
        names: Sequence[str] = (),
        best_per_class: bool = False,
        realms: Sequence[str] = (),
    ) -> RankingRead:
        params: dict[str, Any] = {
            "guild": list(guilds),
            "guildless": guildless,
            "class_name": list(class_names),
            "spec": list(specs),
            "role": list(roles),
            "name": list(names),
            "realm": list(realms),
            "best_per_class": best_per_class,
            "limit": limit,
            "offset": offset,
        }
        payload = await self._get(RANKING_PATH, params)
        try:
            return _ranking.validate_python(payload)
        except ValidationError as error:
            raise ApiError(f"Unexpected response format of {RANKING_PATH}") from error

    async def tournament(
        self, *, region: str, realm: str, guild: str, tournament_format: str
    ) -> TournamentRead:
        payload = await self._get(
            TOURNAMENT_PATH,
            {
                "region": region,
                "realm": realm,
                "guild": guild,
                "format": tournament_format,
            },
        )
        try:
            return _tournament.validate_python(payload)
        except ValidationError as error:
            raise ApiError(f"Unexpected response format of {TOURNAMENT_PATH}") from error

    async def raids(self) -> list[RaidRead]:
        payload = await self._get(RAIDS_PATH, {})
        try:
            return _raids.validate_python(payload)
        except ValidationError as error:
            raise ApiError(f"Unexpected response format of {RAIDS_PATH}") from error

    async def forever_progress(self, *, limit: int, tier: int | None = None) -> ForeverProgressRead:
        params = {"limit": limit} if tier is None else {"limit": limit, "tier": tier}
        payload = await self._get(FOREVER_PROGRESS_PATH, params)
        try:
            return _forever_progress.validate_python(payload)
        except ValidationError as error:
            raise ApiError(f"Unexpected response format of {FOREVER_PROGRESS_PATH}") from error

    async def raid_progress(self, *, raid: str | None, limit: int) -> RaidProgressRead:
        params: dict[str, Any] = {"limit": limit}
        if raid is not None:
            params["raid"] = raid
        payload = await self._get(RAID_PROGRESS_PATH, params)
        try:
            return _raid_progress.validate_python(payload)
        except ValidationError as error:
            raise ApiError(f"Unexpected response format of {RAID_PROGRESS_PATH}") from error
