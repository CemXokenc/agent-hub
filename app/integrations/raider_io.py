"""Client for the external raider.io API.

This package is the only place that knows about raider.io. The rest of the application
works with our own schemas, so when raider.io changes its format only this file needs fixing.
"""

from collections.abc import Sequence
from datetime import datetime
from http import HTTPStatus
from typing import Any

import httpx
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError

from app.core.config import settings
from app.integrations.constants import (
    BOSS_ATTEMPTS_BOSS,
    BOSS_ATTEMPTS_PATH,
    BOSS_ATTEMPTS_PERIOD,
    CHARACTER_PROFILE_FIELDS,
    CHARACTER_PROFILE_PATH,
    GUILD_ENCOUNTERS_FIELD,
    GUILD_MEMBERS_FIELDS,
    GUILD_PROFILE_PATH,
    GUILD_RAID_FIELDS,
    LIVE_RAID_PROGRESS_PATH,
    LIVE_RAID_PULLS_PATH,
    NOT_FOUND_MESSAGE,
    PRIVATE_PROFILE_MESSAGE,
    RAIDER_IO_BASE_URL,
    REQUEST_TIMEOUT_SECONDS,
    SEASON_CUTOFFS_PATH,
)
from app.integrations.resilience import RateLimiter, ResilientTransport


class RaiderIoError(Exception):
    """Any failure while talking to raider.io."""


class GuildNotFoundError(RaiderIoError):
    """raider.io does not know this guild (HTTP 404)."""


class CharacterNotFoundError(RaiderIoError):
    """raider.io does not know this character (HTTP 404)."""


class CharacterPrivateError(RaiderIoError):
    """The owner hides this character's profile (HTTP 403 "Profile is private")."""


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


class RaiderIoRaidProgress(BaseModel):
    model_config = ConfigDict(extra="ignore")

    summary: str = ""  # "3/9 H"
    total_bosses: int = 0
    # Kills of all time: they include kills made after the season.
    normal_bosses_killed: int = 0
    heroic_bosses_killed: int = 0
    mythic_bosses_killed: int = 0


class RaiderIoRaidRank(BaseModel):
    model_config = ConfigDict(extra="ignore")

    world: int | None = None  # 0 or None: not ranked


class RaiderIoKill(BaseModel):
    """A boss the guild has defeated, as the guild profile lists it."""

    model_config = ConfigDict(extra="ignore", validate_by_name=True, validate_by_alias=True)

    name: str
    defeated_at: AwareDatetime | None = Field(default=None, alias="defeatedAt")


class RaiderIoGuildRaids(BaseModel):
    """Raid progress and rankings of a guild, by raid slug (and by difficulty for rankings)."""

    model_config = ConfigDict(extra="ignore")

    name: str
    raid_progression: dict[str, RaiderIoRaidProgress]
    raid_rankings: dict[str, dict[str, RaiderIoRaidRank]]
    raid_encounters: list[RaiderIoKill] | None = None  # only when asked for


class _Encounter(BaseModel):
    model_config = ConfigDict(extra="ignore", validate_by_name=True, validate_by_alias=True)

    defeated_at: AwareDatetime | None = Field(default=None, alias="defeatedAt")


class _Encounters(BaseModel):
    model_config = ConfigDict(extra="ignore")

    # Required: raider.io silently drops a field it does not know, that must not read as "no kills".
    raid_encounters: list[_Encounter]


class _Attempt(BaseModel):
    model_config = ConfigDict(extra="ignore", validate_by_name=True, validate_by_alias=True)

    overall_percent: float | None = Field(default=None, alias="overallPercent")


class _Attempts(BaseModel):
    model_config = ConfigDict(extra="ignore")

    attempts: list[_Attempt] = Field(default_factory=list)


class _LiveBossRef(BaseModel):
    model_config = ConfigDict(extra="ignore")

    wow_encounter_id: int = Field(alias="wowEncounterId")
    name: str


class RaiderIoLiveBoss(BaseModel):
    """Live tracking of one boss: the kill and the pulls of a guild."""

    model_config = ConfigDict(extra="ignore")

    boss: _LiveBossRef
    is_defeated: bool = Field(alias="isDefeated")  # raider.io sends 1 or false
    pull_count: int = Field(alias="pullCount", ge=0)  # 0: no data
    # Without pulls raider.io says 100, which means nothing.
    best_percent: float | None = Field(default=None, alias="bestPercent", ge=0, le=100)
    pull_ended_at: AwareDatetime | None = Field(default=None, alias="pullEndedAt")


class _LiveRaidProgress(BaseModel):
    model_config = ConfigDict(extra="ignore")

    bosses: list[RaiderIoLiveBoss]


class _PullDetail(BaseModel):
    model_config = ConfigDict(extra="ignore")

    is_success: bool
    pull_ended_at: AwareDatetime | None = None


class _PulledBoss(BaseModel):
    model_config = ConfigDict(extra="ignore", validate_by_name=True, validate_by_alias=True)

    wow_encounter_id: int = Field(alias="wowEncounterId")


class _BossPulls(BaseModel):
    model_config = ConfigDict(extra="ignore")

    encounter: _PulledBoss
    details: list[_PullDetail]


class _RaidPulls(BaseModel):
    model_config = ConfigDict(extra="ignore")

    pulls: list[_BossPulls]


class _CutoffQuantile(BaseModel):
    model_config = ConfigDict(extra="ignore")

    quantile_min_value: float = Field(alias="quantileMinValue")


class _CutoffGroup(BaseModel):
    model_config = ConfigDict(extra="ignore")

    overall: _CutoffQuantile = Field(alias="all")  # all factions together


class _SeasonCutoffs(BaseModel):
    model_config = ConfigDict(extra="ignore")

    p999: _CutoffGroup
    p990: _CutoffGroup


class RaiderIoCutoffs(BaseModel):
    """The lowest overall M+ scores that are still in the top of a region."""

    top_0_1_percent: float  # raider.io's p999
    top_1_percent: float  # raider.io's p990


class _SeasonCutoffsResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    cutoffs: _SeasonCutoffs


def make_client(base_url: str = RAIDER_IO_BASE_URL) -> httpx.AsyncClient:
    """Create an HTTP client with a request budget and automatic retries.

    Reusing one client for many requests is faster (connection reuse). The limiter lives
    inside the client, so everything that uses this client shares one budget.
    """
    transport = ResilientTransport(
        httpx.AsyncHTTPTransport(),
        limiter=RateLimiter(settings.raider_io_max_requests, settings.raider_io_window_seconds),
    )
    return httpx.AsyncClient(
        base_url=base_url, timeout=REQUEST_TIMEOUT_SECONDS, transport=transport
    )


def _says_not_found(response: httpx.Response) -> bool:
    """raider.io may report a missing resource as HTTP 400 with "Could not find ..."."""
    if response.status_code != HTTPStatus.BAD_REQUEST:
        return False
    try:
        message = response.json().get("message", "")
    except (ValueError, AttributeError):
        return False
    return str(message).lower().startswith(NOT_FOUND_MESSAGE)


def _says_private(response: httpx.Response) -> bool:
    """raider.io answers 403 with "Profile is private" when the owner hides a character."""
    if response.status_code != HTTPStatus.FORBIDDEN:
        return False
    try:
        message = response.json().get("message", "")
    except (ValueError, AttributeError):
        return False
    return str(message).lower().startswith(PRIVATE_PROFILE_MESSAGE)


async def _get_json(
    client: httpx.AsyncClient,
    path: str,
    params: dict[str, str],
    *,
    not_found: RaiderIoError,
    private: RaiderIoError | None = None,
) -> Any:
    """GET a JSON document, translating every failure into a RaiderIoError.

    `not_found` is the exception to raise on HTTP 404 (it differs per resource type).
    `private` is the one to raise when raider.io says the profile is private; without it a
    403 is an ordinary failure. Any other 403 (for example a block of our client) stays one.
    """
    # The client is passed in (not created here) so tests can inject a fake one
    # and never touch the real network.
    try:
        response = await client.get(path, params=params)
    except httpx.HTTPError as error:
        raise RaiderIoError(f"Network error: {error}") from error

    if response.status_code == HTTPStatus.NOT_FOUND or _says_not_found(response):
        raise not_found
    if private is not None and _says_private(response):
        raise private
    try:
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as error:
        # raider.io answers 400 for things like a region/realm pair that does not exist
        # (for example an EU realm requested with region "us"), so hint at the likely cause.
        hint = (
            " (check the region and realm)"
            if response.status_code == HTTPStatus.BAD_REQUEST
            else ""
        )
        raise RaiderIoError(f"raider.io returned {response.status_code}{hint}") from error
    except ValueError as error:
        raise RaiderIoError("Unexpected response format from raider.io") from error


async def fetch_guild(
    client: httpx.AsyncClient, *, region: str, realm: str, name: str
) -> RaiderIoGuild:
    """Fetch a guild profile together with its members (`fields=members`)."""
    payload = await _get_json(
        client,
        GUILD_PROFILE_PATH,
        {"region": region, "realm": realm, "name": name, "fields": GUILD_MEMBERS_FIELDS},
        not_found=GuildNotFoundError(f"Guild {name!r} ({region}/{realm}) not found"),
    )
    try:
        return RaiderIoGuild.model_validate(payload)
    except ValidationError as error:
        raise RaiderIoError("Unexpected response format from raider.io") from error


async def fetch_character(
    client: httpx.AsyncClient, *, region: str, realm: str, name: str
) -> RaiderIoCharacterProfile:
    """Fetch a character profile with the current guild and current season M+ scores.

    Raises CharacterNotFoundError (unknown character) and CharacterPrivateError (hidden profile).
    """
    payload = await _get_json(
        client,
        CHARACTER_PROFILE_PATH,
        {
            "region": region,
            "realm": realm,
            "name": name,
            "fields": CHARACTER_PROFILE_FIELDS,
        },
        not_found=CharacterNotFoundError(f"Character {name!r} ({region}/{realm}) not found"),
        private=CharacterPrivateError(f"Profile of {name!r} ({region}/{realm}) is private"),
    )
    try:
        return RaiderIoCharacterProfile.model_validate(payload)
    except ValidationError as error:
        raise RaiderIoError("Unexpected response format from raider.io") from error


async def fetch_season_cutoffs(
    client: httpx.AsyncClient, *, season: str, region: str
) -> RaiderIoCutoffs:
    """The top 0.1% and top 1% cutoffs of a region in a season (one request)."""
    payload = await _get_json(
        client,
        SEASON_CUTOFFS_PATH,
        {"season": season, "region": region},
        not_found=RaiderIoError(f"No cutoffs for {season} in {region}"),
    )
    try:
        cutoffs = _SeasonCutoffsResponse.model_validate(payload).cutoffs
    except ValidationError as error:
        raise RaiderIoError("Unexpected response format from raider.io") from error
    return RaiderIoCutoffs(
        top_0_1_percent=cutoffs.p999.overall.quantile_min_value,
        top_1_percent=cutoffs.p990.overall.quantile_min_value,
    )


async def fetch_guild_raids(
    client: httpx.AsyncClient,
    *,
    region: str,
    realm: str,
    name: str,
    raids: Sequence[str],
    kills_of: tuple[str, str] | None = None,
) -> RaiderIoGuildRaids:
    """Fetch a guild profile with its progress and rankings in the given raids (one request).

    `kills_of` is (raid, difficulty): the same request then also lists the bosses defeated there.
    """
    slugs = ":".join(raids)
    fields = [f"{field}:{slugs}" for field in GUILD_RAID_FIELDS]
    if kills_of is not None:
        fields.append(":".join((GUILD_ENCOUNTERS_FIELD, *kills_of)))
    payload = await _get_json(
        client,
        GUILD_PROFILE_PATH,
        {
            "region": region,
            "realm": realm,
            "name": name,
            "fields": ",".join(fields),
        },
        not_found=GuildNotFoundError(f"Guild {name!r} ({region}/{realm}) not found"),
    )
    try:
        found = RaiderIoGuildRaids.model_validate(payload)
    except ValidationError as error:
        raise RaiderIoError("Unexpected response format from raider.io") from error
    # raider.io silently drops a field it does not know, that must not read as "no kills".
    if kills_of is not None and found.raid_encounters is None:
        raise RaiderIoError("Unexpected response format from raider.io")
    return found


async def fetch_raid_encounters(
    client: httpx.AsyncClient,
    *,
    region: str,
    realm: str,
    name: str,
    raid: str,
    difficulty: str,
) -> list[datetime | None]:
    """When the guild first killed each boss it has defeated in a raid on one difficulty."""
    payload = await _get_json(
        client,
        GUILD_PROFILE_PATH,
        {
            "region": region,
            "realm": realm,
            "name": name,
            "fields": f"{GUILD_ENCOUNTERS_FIELD}:{raid}:{difficulty}",
        },
        not_found=GuildNotFoundError(f"Guild {name!r} ({region}/{realm}) not found"),
    )
    try:
        encounters = _Encounters.model_validate(payload).raid_encounters
    except ValidationError as error:
        raise RaiderIoError("Unexpected response format from raider.io") from error
    return [encounter.defeated_at for encounter in encounters]


async def fetch_boss_attempts(
    client: httpx.AsyncClient,
    *,
    raid: str,
    difficulty: str,
    region: str,
    realm: str,
    guild: str,
) -> list[float | None]:
    """The pulls of the boss the guild is progressing now (live tracking, until the kill).

    One item per pull: the boss health left at its end, None when raider.io has no figure.
    """
    payload = await _get_json(
        client,
        BOSS_ATTEMPTS_PATH,
        {
            "raid": raid,
            "boss": BOSS_ATTEMPTS_BOSS,
            "difficulty": difficulty,
            "region": region,
            "realm": realm,
            "guild": guild,
            "period": BOSS_ATTEMPTS_PERIOD,
        },
        not_found=RaiderIoError(f"No boss attempts of {guild!r} in {raid}"),
    )
    try:
        attempts = _Attempts.model_validate(payload).attempts
    except ValidationError as error:
        raise RaiderIoError("Unexpected response format from raider.io") from error
    return [attempt.overall_percent for attempt in attempts]


async def fetch_live_raid_progress(
    client: httpx.AsyncClient,
    *,
    raid: str,
    difficulty: str,
    region: str,
    realm: str,
    guild: str,
) -> list[RaiderIoLiveBoss]:
    """Every boss of a raid as live tracking sees it for a guild (one request)."""
    payload = await _get_json(
        client,
        LIVE_RAID_PROGRESS_PATH,
        {
            "raid": raid,
            "difficulty": difficulty,
            "region": region,
            "realm": realm,
            "guild": guild,
        },
        not_found=GuildNotFoundError(f"Guild {guild!r} ({region}/{realm}) not found"),
    )
    try:
        return _LiveRaidProgress.model_validate(payload).bosses
    except ValidationError as error:
        raise RaiderIoError("Unexpected response format from raider.io") from error


async def fetch_first_kill_times(
    client: httpx.AsyncClient,
    *,
    raid: str,
    difficulty: str,
    region: str,
    realm: str,
    guild: str,
) -> dict[int, datetime]:
    """When each boss was first killed among the tracked pulls, by WoW encounter id."""
    payload = await _get_json(
        client,
        LIVE_RAID_PULLS_PATH,
        {
            "raid": raid,
            "difficulty": difficulty,
            "region": region,
            "realm": realm,
            "guild": guild,
        },
        not_found=GuildNotFoundError(f"Guild {guild!r} ({region}/{realm}) not found"),
    )
    try:
        bosses = _RaidPulls.model_validate(payload).pulls
    except ValidationError as error:
        raise RaiderIoError("Unexpected response format from raider.io") from error
    found: dict[int, datetime] = {}
    for boss in bosses:
        kills = [p.pull_ended_at for p in boss.details if p.is_success and p.pull_ended_at]
        if kills:
            found[boss.encounter.wow_encounter_id] = min(kills)
    return found
