"""Client of the Warcraft Logs API v2 (GraphQL) of WoW Forever."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.integrations.constants import (
    REQUEST_TIMEOUT_SECONDS,
    WCL_BASE_URL,
    WCL_GRAPHQL_PATH,
    WCL_MAX_PAGES,
    WCL_MAX_REQUESTS,
    WCL_REPORTS_PER_PAGE,
    WCL_TOKEN_PATH,
    WCL_WINDOW_SECONDS,
)
from app.integrations.resilience import RateLimiter, ResilientTransport

_ZONES = """{ worldData { expansions { zones { id name encounters { id name } } } } }"""
_GUILD = """query($name: String!, $server: String!, $region: String!) { guildData {
  guild(name: $name, serverSlug: $server, serverRegion: $region) { id } } }"""
_REPORTS = """query($id: Int!, $page: Int!, $limit: Int!, $since: Float) {
  rateLimitData { limitPerHour pointsSpentThisHour }
  reportData { reports(guildID: $id, page: $page, limit: $limit, startTime: $since) {
    has_more_pages
    data { startTime fights(killType: Encounters) { encounterID kill startTime bossPercentage } }
  } } }"""


class WarcraftLogsError(Exception):
    """Warcraft Logs did not give a usable answer."""


class _Answer(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Encounter(_Answer):
    id: int
    name: str


class Zone(_Answer):
    id: int
    name: str
    encounters: list[Encounter] = Field(default_factory=list)


class _Fight(_Answer):
    encounter_id: int = Field(alias="encounterID")
    kill: bool | None = None
    start_time: float = Field(alias="startTime")  # ms after the start of the report
    boss_percentage: float | None = Field(default=None, alias="bossPercentage")


class _Report(_Answer):
    start_time: float = Field(alias="startTime")  # ms since the epoch
    fights: list[_Fight] | None = None


class _ReportPage(_Answer):
    has_more_pages: bool
    data: list[_Report]


class _Points(_Answer):
    limit: float = Field(alias="limitPerHour")
    spent: float = Field(alias="pointsSpentThisHour")


@dataclass(frozen=True)
class Pull:
    encounter_id: int
    started_at: datetime
    is_kill: bool
    boss_percent: float | None


class WarcraftLogsClient:
    def __init__(self, http: httpx.AsyncClient, client_id: str, client_secret: str) -> None:
        self._http = http
        self._auth = (client_id, client_secret)
        self._token: str | None = None
        self.points_left: float | None = None  # of this hour, known after the first reports

    async def _post(self, path: str, **kwargs: Any) -> Any:
        try:
            response = await self._http.post(path, **kwargs)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as error:
            status = error.response.status_code
            raise WarcraftLogsError(f"Warcraft Logs returned {status}") from error
        except (httpx.HTTPError, ValueError) as error:
            raise WarcraftLogsError(f"Warcraft Logs request failed: {error!r}") from error

    async def _query(self, query: str, variables: dict[str, Any] | None = None) -> Any:
        if self._token is None:
            body = await self._post(
                WCL_TOKEN_PATH, data={"grant_type": "client_credentials"}, auth=self._auth
            )
            self._token = str(body.get("access_token", ""))
        body = await self._post(
            WCL_GRAPHQL_PATH,
            json={"query": query, "variables": variables or {}},
            headers={"Authorization": f"Bearer {self._token}"},
        )
        if body.get("errors") or not body.get("data"):
            messages = [str(error.get("message")) for error in body.get("errors") or []]
            raise WarcraftLogsError(f"Warcraft Logs query failed: {messages[:3]}")
        return body["data"]

    async def fetch_zones(self) -> list[Zone]:
        data = await self._query(_ZONES)
        try:
            return [
                Zone.model_validate(zone)
                for expansion in data["worldData"]["expansions"]
                for zone in expansion["zones"]
            ]
        except (KeyError, TypeError, ValidationError) as error:
            raise WarcraftLogsError("Unexpected response format of zones") from error

    async def find_guild_id(self, *, region: str, server: str, name: str) -> int | None:
        data = await self._query(_GUILD, {"name": name, "server": server, "region": region})
        guild = (data.get("guildData") or {}).get("guild")
        return int(guild["id"]) if guild else None

    async def fetch_pulls(self, guild_id: int, since: datetime | None) -> list[Pull]:
        """Every boss pull in the reports of a guild that started after `since`."""
        pulls: list[Pull] = []
        for page in range(1, WCL_MAX_PAGES + 1):
            data = await self._query(
                _REPORTS,
                {
                    "id": guild_id,
                    "page": page,
                    "limit": WCL_REPORTS_PER_PAGE,
                    "since": since.timestamp() * 1000 if since else None,
                },
            )
            try:
                points = _Points.model_validate(data["rateLimitData"])
                reports = _ReportPage.model_validate(data["reportData"]["reports"])
            except (KeyError, TypeError, ValidationError) as error:
                raise WarcraftLogsError("Unexpected response format of reports") from error
            self.points_left = points.limit - points.spent
            pulls += [
                Pull(
                    encounter_id=fight.encounter_id,
                    started_at=datetime.fromtimestamp(
                        (report.start_time + fight.start_time) / 1000, UTC
                    ),
                    is_kill=bool(fight.kill),
                    boss_percent=fight.boss_percentage,
                )
                for report in reports.data
                for fight in report.fights or []
            ]
            if not reports.has_more_pages:
                return pulls
        raise WarcraftLogsError(f"More than {WCL_MAX_PAGES} pages of reports")


def make_wcl_http(transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=WCL_BASE_URL,
        timeout=REQUEST_TIMEOUT_SECONDS,
        transport=transport
        or ResilientTransport(
            httpx.AsyncHTTPTransport(),
            limiter=RateLimiter(WCL_MAX_REQUESTS, WCL_WINDOW_SECONDS),
        ),
    )
