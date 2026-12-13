"""Client of our own REST API. The bot gets all its data through this module."""

from typing import Any

import httpx
from pydantic import TypeAdapter, ValidationError

from app.modules.wow.schemas import GuildRead, UwfKillRead

PAGE_SIZE = 200  # the largest page the API allows

_guilds = TypeAdapter(list[GuildRead])
_kills = TypeAdapter(list[UwfKillRead])


class ApiError(Exception):
    """The API is unreachable or gave an answer we cannot use."""


class ApiClient:
    def __init__(self, client: httpx.AsyncClient) -> None:
        # The client is passed in (with base_url set), so tests can fake the transport.
        self._client = client

    async def _get(self, path: str, params: dict[str, Any]) -> Any:
        try:
            response = await self._client.get(path, params=params)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as error:  # ValueError: the body is not JSON
            raise ApiError(f"GET {path} failed: {error!r}") from error

    async def tracked_guilds(self) -> list[GuildRead]:
        """All tracked guilds: walks through every page of the API."""
        guilds: list[GuildRead] = []
        while True:
            payload = await self._get(
                "/guilds", {"tracked": True, "limit": PAGE_SIZE, "offset": len(guilds)}
            )
            try:
                page = _guilds.validate_python(payload)
            except ValidationError as error:
                raise ApiError("Unexpected response format of /guilds") from error
            guilds.extend(page)
            if len(page) < PAGE_SIZE:
                return guilds

    async def uwf_kills(self, *, game_version: str) -> list[UwfKillRead]:
        """The whole UWF history, seasons in chronological order."""
        payload = await self._get("/uwf", {"game_version": game_version})
        try:
            return _kills.validate_python(payload)
        except ValidationError as error:
            raise ApiError("Unexpected response format of /uwf") from error
