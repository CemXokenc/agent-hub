"""Client for the external raider.io API.

This package is the only place that knows about raider.io. The rest of the application
works with our own schemas, so when raider.io changes its format only this file needs fixing.
"""

from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.config import settings
from app.integrations.resilience import RateLimiter, ResilientTransport

BASE_URL = "https://raider.io/api/v1"


class RaiderIoError(Exception):
    """Any failure while talking to raider.io."""


class GuildNotFoundError(RaiderIoError):
    """raider.io does not know this guild (HTTP 404)."""


class CharacterNotFoundError(RaiderIoError):
    """raider.io does not know this character (HTTP 404)."""


class RaiderIoCharacter(BaseModel):
    """A guild member as described by raider.io. Only the fields we need."""

    # validate_by_name: the Python field `class_name` can be filled by its own name as well
    # as by the alias "class" (the key raider.io uses; `class` is reserved in Python).
    model_config = ConfigDict(extra="ignore", validate_by_name=True, validate_by_alias=True)

    name: str
    realm: str  # a display name such as "Tarren Mill", not a slug
    class_name: str | None = Field(default=None, alias="class")
    active_spec_name: str | None = None


class RaiderIoMember(BaseModel):
    """One entry of the guild's `members` list (it also has a rank, which we ignore for now)."""

    model_config = ConfigDict(extra="ignore")

    character: RaiderIoCharacter


class RaiderIoGuild(BaseModel):
    """Guild profile: the guild name plus its members."""

    model_config = ConfigDict(extra="ignore")

    name: str
    members: list[RaiderIoMember] = Field(default_factory=list)


class RaiderIoGuildRef(BaseModel):
    """The guild a character currently belongs to, as written in the character profile."""

    model_config = ConfigDict(extra="ignore")

    name: str
    realm: str  # display name, e.g. "Tarren Mill"


class RaiderIoScores(BaseModel):
    """Mythic+ scores of one season."""

    model_config = ConfigDict(extra="ignore", validate_by_name=True, validate_by_alias=True)

    score_all: float = Field(default=0, alias="all")
    score_dps: float = Field(default=0, alias="dps")
    score_healer: float = Field(default=0, alias="healer")
    score_tank: float = Field(default=0, alias="tank")
    score_spec_0: float = Field(default=0, alias="spec_0")
    score_spec_1: float = Field(default=0, alias="spec_1")
    score_spec_2: float = Field(default=0, alias="spec_2")
    score_spec_3: float = Field(default=0, alias="spec_3")


class RaiderIoSeasonScores(BaseModel):
    model_config = ConfigDict(extra="ignore")

    season: str  # e.g. "season-mn-2"
    scores: RaiderIoScores


class RaiderIoCharacterProfile(RaiderIoCharacter):
    """A character profile. The guild is None when the character has no guild."""

    guild: RaiderIoGuildRef | None = None
    mythic_plus_scores_by_season: list[RaiderIoSeasonScores] = Field(default_factory=list)


def make_client() -> httpx.AsyncClient:
    """Create an HTTP client with a request budget and automatic retries.

    Reusing one client for many requests is faster (connection reuse). The limiter lives
    inside the client, so everything that uses this client shares one budget.
    """
    transport = ResilientTransport(
        httpx.AsyncHTTPTransport(),
        limiter=RateLimiter(settings.raider_io_max_requests, settings.raider_io_window_seconds),
    )
    return httpx.AsyncClient(base_url=BASE_URL, timeout=30, transport=transport)


def _says_not_found(response: httpx.Response) -> bool:
    """raider.io may report a missing resource as HTTP 400 with "Could not find ..."."""
    if response.status_code != 400:
        return False
    try:
        message = response.json().get("message", "")
    except (ValueError, AttributeError):
        return False
    return str(message).lower().startswith("could not find")


async def _get_json(
    client: httpx.AsyncClient,
    path: str,
    params: dict[str, str],
    *,
    not_found: RaiderIoError,
) -> Any:
    """GET a JSON document, translating every failure into a RaiderIoError.

    `not_found` is the exception to raise on HTTP 404 (it differs per resource type).
    """
    # The client is passed in (not created here) so tests can inject a fake one
    # and never touch the real network.
    try:
        response = await client.get(path, params=params)
    except httpx.HTTPError as error:
        raise RaiderIoError(f"Network error: {error}") from error

    if response.status_code == 404 or _says_not_found(response):
        raise not_found
    try:
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as error:
        # raider.io answers 400 for things like a region/realm pair that does not exist
        # (for example an EU realm requested with region "us"), so hint at the likely cause.
        hint = " (check the region and realm)" if response.status_code == 400 else ""
        raise RaiderIoError(f"raider.io returned {response.status_code}{hint}") from error
    except ValueError as error:
        raise RaiderIoError("Unexpected response format from raider.io") from error


async def fetch_guild(
    client: httpx.AsyncClient, *, region: str, realm: str, name: str
) -> RaiderIoGuild:
    """Fetch a guild profile together with its members (`fields=members`)."""
    payload = await _get_json(
        client,
        "/guilds/profile",
        {"region": region, "realm": realm, "name": name, "fields": "members"},
        not_found=GuildNotFoundError(f"Guild {name!r} ({region}/{realm}) not found"),
    )
    try:
        return RaiderIoGuild.model_validate(payload)
    except ValidationError as error:
        raise RaiderIoError("Unexpected response format from raider.io") from error


async def fetch_character(
    client: httpx.AsyncClient, *, region: str, realm: str, name: str
) -> RaiderIoCharacterProfile:
    """Fetch a character profile with the current guild and current season M+ scores."""
    payload = await _get_json(
        client,
        "/characters/profile",
        {
            "region": region,
            "realm": realm,
            "name": name,
            "fields": "guild,mythic_plus_scores_by_season:current",
        },
        not_found=CharacterNotFoundError(f"Character {name!r} ({region}/{realm}) not found"),
    )
    try:
        return RaiderIoCharacterProfile.model_validate(payload)
    except ValidationError as error:
        raise RaiderIoError("Unexpected response format from raider.io") from error
