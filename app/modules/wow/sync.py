"""Sync use cases: raider.io -> our database.

This is orchestration: it connects the integration (raider.io) with the service (database).
It lives in its own file so that the CLI scripts today and the background worker tomorrow
call exactly the same code.

Transaction rules differ per function (see each docstring):
  * sync_guild / sync_known_guild / add_character do NOT commit, the caller owns the transaction;
  * sync_tracked_guilds / sync_characters open their own transactions, because they have to
    commit item by item.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from enum import StrEnum
from functools import cache
from typing import Any

import httpx
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.integrations.raider_io import (
    CharacterNotFoundError,
    CharacterPrivateError,
    RaiderIoCharacterProfile,
    RaiderIoError,
    RaiderIoGuild,
    RaiderIoGuildRaids,
    fetch_boss_attempts,
    fetch_character,
    fetch_guild,
    fetch_guild_raids,
    fetch_raid_encounters,
    fetch_season_cutoffs,
)
from app.modules.wow.constants import (
    CHARACTERS_BATCH_LIMIT,
    ERROR_TEXT_LIMIT,
    MAX_CONSECUTIVE_FAILURES,
    OUTCOME_MISSING,
    OUTCOME_NO_LONGER_STORED,
    OUTCOME_PRIVATE,
    SYNC_KIND_CHARACTERS,
    SYNC_KIND_CUTOFFS,
    SYNC_KIND_GUILDS,
    SYNC_KIND_RAID_HISTORY,
    SYNC_KIND_RAID_PROGRESS,
    SYNC_KIND_RAID_RECHECK,
)
from app.modules.wow.game_versions import DEFAULT_VERSION, SYNCABLE_VERSIONS, ensure_syncable
from app.modules.wow.models import Character, Guild, GuildRaidProgress, SyncRun, SyncStatus
from app.modules.wow.raid_progress import (
    insert_missing_raid_progress,
    list_stored_raids,
    lock_guild_raid_progress,
    upsert_raid_progress,
)
from app.modules.wow.raids import (
    CURRENT_RAID,
    DIFFICULTY_RANK,
    LETTER_OF_DIFFICULTY,
    PREVIOUS_ENDS,
    RAIDS,
    Raid,
    RaidDifficulty,
    parse_summary,
    summarize_attempts,
)
from app.modules.wow.realms import display_realm_name, matches_display_name
from app.modules.wow.regions import Region, parse_region
from app.modules.wow.schemas import CharacterCreate, GuildCreate
from app.modules.wow.service import (
    find_character,
    find_guild_by_display_realm,
    get_current_season,
    get_or_create_season,
    list_characters_to_sync,
    list_tracked_guilds,
    record_scores,
    upsert_characters,
    upsert_cutoff,
    upsert_guild,
)
from app.modules.wow.utils import normalize_realm_slug

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SyncResult:
    guild: Guild
    characters_saved: int


@cache  # one warning per realm and process, not one per character
def _check_realm_name(name: str) -> None:
    if not matches_display_name(name):
        logger.warning(
            "Realm %r would be shown as %r: add it to REALM_NAMES in realms.py",
            name,
            display_realm_name(normalize_realm_slug(name)),
        )


def _characters_from_profile(
    game_version: str, region: str, profile: RaiderIoGuild
) -> list[CharacterCreate]:
    """Translate raider.io's shape into our own schema; this is the anti-corruption boundary."""
    for member in profile.members:
        _check_realm_name(member.character.realm)
    return [
        CharacterCreate(
            game_version=game_version,
            region=region,
            realm_slug=member.character.realm,
            name=member.character.name,
            class_name=member.character.class_name,
            active_spec=member.character.active_spec_name,
        )
        for member in profile.members
    ]


async def sync_guild(
    session: AsyncSession,
    client: httpx.AsyncClient,
    *,
    region: str,
    realm: str,
    name: str,
    game_version: str = DEFAULT_VERSION.value,
    track: bool = False,
) -> SyncResult:
    """Fetch a guild (by what the user typed) with its members and store everything.

    With `track=True` the guild is also marked as tracked, which is what "add this guild"
    means: from now on every bulk sync refreshes it.

    Raises UnsupportedGameVersionError / UnsupportedRegionError / GuildNotFoundError /
    RaiderIoError. The network call happens BEFORE any database write, so a failed fetch leaves
    the database untouched. Does not commit.
    """
    ensure_syncable(game_version)
    region = parse_region(region).value
    realm = normalize_realm_slug(realm)
    profile = await fetch_guild(client, region=region, realm=realm, name=name)

    # Use the canonical name returned by raider.io, not what the user typed. Combined with the
    # case-insensitive identity in the database, "grim", "GRIM" and "Grim" are one guild.
    guild = await upsert_guild(
        session,
        GuildCreate(game_version=game_version, region=region, realm_slug=realm, name=profile.name),
    )
    saved = await upsert_characters(
        session, guild.id, _characters_from_profile(game_version, region, profile)
    )
    guild.last_synced_at = datetime.now(UTC)
    if track:
        guild.is_tracked = True
    return SyncResult(guild=guild, characters_saved=saved)


async def sync_known_guild(session: AsyncSession, client: httpx.AsyncClient, guild: Guild) -> int:
    """Refresh the members of a guild that is already in our database. Does not commit."""
    profile = await fetch_guild(
        client, region=guild.region, realm=guild.realm_slug, name=guild.name
    )
    if profile.name != guild.name:
        if profile.name.lower() == guild.name.lower():
            # Only the capitalization differs: adopt raider.io's spelling. Safe, because the
            # identity of a guild ignores case.
            guild.name = profile.name
        else:
            # raider.io answered with a different guild name than the one we asked for. This
            # is how a duplicate or an alias in the guild list shows up, so make it visible.
            logger.warning(
                "Guild %s/%s/%s was resolved by raider.io as %r: possible duplicate or alias",
                guild.region,
                guild.realm_slug,
                guild.name,
                profile.name,
            )
    saved = await upsert_characters(
        session,
        guild.id,
        _characters_from_profile(guild.game_version, guild.region, profile),
    )
    guild.last_synced_at = datetime.now(UTC)
    return saved


@dataclass(frozen=True)
class AddCharacterResult:
    character: Character
    created: bool  # False: the character was already known and has just been refreshed
    guild_name: str | None  # the guild raider.io reports for the character (None: no guild)
    guild: Guild | None  # that guild as stored in OUR database (None: not one of ours)


async def _current_guild(
    session: AsyncSession,
    profile: RaiderIoCharacterProfile,
    *,
    game_version: str,
    region: str,
    previous_guild_id: int | None,
) -> Guild | None:
    """Which of OUR guilds the profile says the character is in (None: none of them)."""
    if profile.guild is None:
        return None
    guild = await find_guild_by_display_realm(
        session,
        game_version=game_version,
        region=region,
        realm=profile.guild.realm,
        name=profile.guild.name,
    )
    if guild is None and previous_guild_id is not None:
        # A realm spelling we cannot match must not unlink a member of the same guild.
        previous = await session.get(Guild, previous_guild_id)
        if previous is not None and previous.name.lower() == profile.guild.name.lower():
            return previous
    return guild


async def _store_scores(
    session: AsyncSession, character: Character, profile: RaiderIoCharacterProfile
) -> None:
    for entry in profile.mythic_plus_scores_by_season:
        season_id = await get_or_create_season(
            session, game_version=character.game_version, slug=entry.season
        )
        await record_scores(
            session,
            character_id=character.id,
            season_id=season_id,
            scores=entry.scores.model_dump(),
        )


def _mark_synced(character: Character) -> None:
    now = datetime.now(UTC)
    character.sync_attempted_at = now
    character.last_synced_at = now
    character.missing_since = None


async def add_character(
    session: AsyncSession,
    client: httpx.AsyncClient,
    *,
    region: str,
    realm: str,
    name: str,
    game_version: str = DEFAULT_VERSION.value,
) -> AddCharacterResult:
    """Add one character (guildless or not) after checking it on raider.io. Does not commit.

    The character's own profile is the freshest truth about its guild, so the stored guild
    link is set from it: a guild we know -> linked; no guild, or a guild we do not store ->
    unlinked. A character that already exists is updated in place, never duplicated.

    Raises UnsupportedGameVersionError / UnsupportedRegionError / CharacterNotFoundError /
    CharacterPrivateError (nothing is stored: a hidden profile has no data) / RaiderIoError.
    """
    ensure_syncable(game_version)
    region = parse_region(region).value
    profile = await fetch_character(
        client, region=region, realm=normalize_realm_slug(realm), name=name
    )

    # Identity comes from raider.io's canonical realm and name, not from what was typed, so
    # "mdsl" on "tarren mill" finds the same row as "Mdsl" on "Tarren Mill".
    realm_slug = normalize_realm_slug(profile.realm)
    existing = await find_character(
        session, game_version=game_version, region=region, realm_slug=realm_slug, name=profile.name
    )

    guild = await _current_guild(
        session,
        profile,
        game_version=game_version,
        region=region,
        previous_guild_id=existing.guild_id if existing is not None else None,
    )

    await upsert_characters(
        session,
        guild.id if guild is not None else None,
        [
            CharacterCreate(
                game_version=game_version,
                region=region,
                realm_slug=realm_slug,
                name=profile.name,
                class_name=profile.class_name,
                active_spec=profile.active_spec_name,
            )
        ],
    )
    stored = await find_character(
        session, game_version=game_version, region=region, realm_slug=realm_slug, name=profile.name
    )
    if stored is None:  # cannot happen: we have just upserted it
        raise RuntimeError("character disappeared right after being stored")
    # This data IS the profile, so it also overrides a previously verified guild link.
    stored.guild_id = guild.id if guild is not None else None
    _mark_synced(stored)
    await _store_scores(session, stored, profile)
    return AddCharacterResult(
        character=stored,
        created=existing is None,
        guild_name=profile.guild.name if profile.guild is not None else None,
        guild=guild,
    )


@dataclass
class _Progress:
    """Mutable counters of one bulk run (so they survive an unexpected crash for reporting)."""

    ok: int = 0
    failed: int = 0
    consecutive_failures: int = 0
    failures: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None  # set when the whole run is aborted or crashes


def _final_status(progress: _Progress) -> SyncStatus:
    if progress.error is not None:
        return SyncStatus.FAILED
    if progress.failed == 0:
        return SyncStatus.SUCCESS
    return SyncStatus.FAILED if progress.ok == 0 else SyncStatus.PARTIAL


async def _finish_run(
    session_factory: async_sessionmaker[AsyncSession], run_id: int, progress: _Progress
) -> SyncRun:
    async with session_factory.begin() as session:
        run = await session.get(SyncRun, run_id)
        if run is None:  # cannot happen: we created it moments ago
            raise RuntimeError(f"sync run {run_id} disappeared")
        run.status = _final_status(progress).value
        run.finished_at = datetime.now(UTC)
        run.items_ok = progress.ok
        run.items_failed = progress.failed
        run.error = progress.error
        run.details = progress.failures
        return run


async def _run_bulk(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    kind: str,
    item: str,
    targets: Sequence[tuple[int, str]],
    process: Callable[[int], Awaitable[str]],
    on_failure: Callable[[int], Awaitable[None]] | None = None,
    max_consecutive_failures: int,
) -> SyncRun:
    """Process items one by one and record the outcome in a `sync_runs` row.

    Design (all of it fixes weaknesses of the old script):
      * `process` saves every item in its OWN transaction: one bad item never rolls back others;
      * a failed item keeps its previously stored data, because we never delete anything;
      * after `max_consecutive_failures` failures in a row we assume raider.io is down and abort
        instead of spending hours on retries (the idea comes from the old bot);
      * the run row is committed at the start, so a crash is visible as a stale "running" row,
        and it is always finalized, even when something unexpected blows up.

    `targets` are (id, label) pairs; `process` returns a short note for the log.
    """
    async with session_factory.begin() as session:
        run = SyncRun(kind=kind, status=SyncStatus.RUNNING.value, items_total=len(targets))
        session.add(run)
        await session.flush()  # assigns run.id without committing yet
        run_id = run.id
    logger.info("Sync run %d started: %d %ss", run_id, len(targets), item)

    progress = _Progress()
    try:
        for item_id, label in targets:
            try:
                note = await process(item_id)
            except (RaiderIoError, ValidationError) as error:
                progress.failed += 1
                progress.consecutive_failures += 1
                progress.failures.append(
                    {f"{item}_id": item_id, item: label, "error": str(error)[:ERROR_TEXT_LIMIT]}
                )
                logger.warning("Failed %s %s: %s", item, label, error)
                if on_failure is not None:
                    await on_failure(item_id)
                if progress.consecutive_failures >= max_consecutive_failures:
                    progress.error = (
                        f"Aborted after {progress.consecutive_failures} consecutive failures: "
                        "raider.io seems to be unavailable"
                    )
                    logger.error(progress.error)
                    break
            else:
                progress.ok += 1
                progress.consecutive_failures = 0
                logger.info("Synced %s %s (%s)", item, label, note)
    except (Exception, asyncio.CancelledError) as error:
        progress.error = f"Unexpected error: {error!r}"
        await _finish_run(session_factory, run_id, progress)
        raise

    run = await _finish_run(session_factory, run_id, progress)
    logger.info(
        "Sync run %d finished: %s (%d ok, %d failed)",
        run.id,
        run.status,
        run.items_ok,
        run.items_failed,
    )
    return run


async def sync_tracked_guilds(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    max_consecutive_failures: int = MAX_CONSECUTIVE_FAILURES,
) -> SyncRun:
    """Refresh the rosters of all tracked guilds (see `_run_bulk` for the guarantees)."""
    syncable = [version.value for version in SYNCABLE_VERSIONS]
    async with session_factory() as session:
        guilds = await list_tracked_guilds(session, game_versions=syncable)
        # Keep plain tuples: ORM objects must not be used after their session is gone.
        targets = [(g.id, f"{g.region}/{g.realm_slug}/{g.name}") for g in guilds]

    async def process(guild_id: int) -> str:
        async with session_factory.begin() as session:
            guild = await session.get(Guild, guild_id)
            if guild is None:  # deleted since the run started
                return OUTCOME_NO_LONGER_STORED
            return f"{await sync_known_guild(session, client, guild)} characters"

    return await _run_bulk(
        session_factory,
        kind=SYNC_KIND_GUILDS,
        item="guild",
        targets=targets,
        process=process,
        max_consecutive_failures=max_consecutive_failures,
    )


async def sync_characters(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    limit: int | None = CHARACTERS_BATCH_LIMIT,
    per_guild: int | None = None,
    max_consecutive_failures: int = MAX_CONSECUTIVE_FAILURES,
) -> SyncRun:
    """Refresh the next `limit` characters of the queue (None: all): scores, class, spec, guild.

    per_guild: at most this many characters of each guild (see `list_characters_to_sync`).

    One request per character. A character unknown to raider.io is marked as missing (and stays
    tracked). A private profile is not a failure: raider.io answered correctly, the data is just
    hidden, so the character only moves to the back of the queue (the owner may open the profile
    later, so it is asked again on the next pass). Any other failure also moves the character to
    the back of the queue, so that permanently broken ones cannot block the rest.
    """
    syncable = [version.value for version in SYNCABLE_VERSIONS]
    async with session_factory() as session:
        characters = await list_characters_to_sync(
            session, game_versions=syncable, limit=limit, per_guild=per_guild
        )
        requests = {
            c.id: {"region": c.region, "realm": c.realm_slug, "name": c.name} for c in characters
        }
    targets = [(key, "/".join(params.values())) for key, params in requests.items()]
    private = 0

    async def postpone(character_id: int) -> None:
        async with session_factory.begin() as session:
            character = await session.get(Character, character_id)
            if character is not None:
                character.sync_attempted_at = datetime.now(UTC)

    async def process(character_id: int) -> str:
        nonlocal private
        # The request runs outside of a transaction: the rate limiter may make it wait minutes.
        try:
            profile = await fetch_character(client, **requests[character_id])
        except CharacterNotFoundError:
            profile = None
        except CharacterPrivateError:
            private += 1
            await postpone(character_id)
            return OUTCOME_PRIVATE
        async with session_factory.begin() as session:
            character = await session.get(Character, character_id)
            if character is None:
                return OUTCOME_NO_LONGER_STORED
            if profile is None:
                character.sync_attempted_at = datetime.now(UTC)
                character.missing_since = character.missing_since or character.sync_attempted_at
                return OUTCOME_MISSING
            await _apply_profile(session, character, profile)
            return "updated"

    run = await _run_bulk(
        session_factory,
        kind=SYNC_KIND_CHARACTERS,
        item="character",
        targets=targets,
        process=process,
        on_failure=postpone,
        max_consecutive_failures=max_consecutive_failures,
    )
    if private:
        logger.info("Sync run %d: %d private profiles (counted as ok)", run.id, private)
    return run


async def _tracked_guild_identities(
    session_factory: async_sessionmaker[AsyncSession],
) -> dict[int, tuple[str, str, str]]:
    """Guild id -> (region, realm slug, name) of the guilds raider.io can be asked about."""
    syncable = [version.value for version in SYNCABLE_VERSIONS]
    async with session_factory() as session:
        guilds = await list_tracked_guilds(session, game_versions=syncable)
        # Plain tuples: ORM objects must not be used after their session is gone.
        return {g.id: (g.region, g.realm_slug, g.name) for g in guilds}


async def sync_raid_progress(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    now: datetime | None = None,
    max_consecutive_failures: int = MAX_CONSECUTIVE_FAILURES,
) -> SyncRun:
    """Refresh the CURRENT raid of ALL tracked guilds (see `_run_bulk` for the guarantees).

    Nothing is asked or written once the season of the raid is over in the guild's region.
    Two requests per guild: its profile (progress and world rank) and the pulls of the boss it is
    progressing. The second one is optional: when it fails the guild is still saved, just without
    pulls and best percent.
    """
    moment = now or datetime.now(UTC)
    identities = await _tracked_guild_identities(session_factory)
    targets = [(guild_id, "/".join(identity)) for guild_id, identity in identities.items()]
    raid = CURRENT_RAID

    async def process(guild_id: int) -> str:
        region, realm, name = identities[guild_id]
        if raid.has_ended(parse_region(region), moment):
            return "season is over"
        raids = await fetch_guild_raids(
            client, region=region, realm=realm, name=name, raids=[raid.slug]
        )
        progress = raids.raid_progression.get(raid.slug)
        parsed = parse_summary(progress.summary) if progress else None
        if parsed is None:  # the guild has not started this raid
            return "no progress"
        killed, total, difficulty = parsed
        rank = raids.raid_rankings.get(raid.slug, {}).get(difficulty.value)
        pulls = best_percent = None
        try:
            percents = await fetch_boss_attempts(
                client,
                raid=raid.slug,
                difficulty=difficulty.value,
                region=region,
                realm=realm,
                guild=name,
            )
        except RaiderIoError as error:
            logger.warning("No pulls of %s in %s: %s", name, raid.slug, error)
        else:
            pulls, best_percent = summarize_attempts(percents, all_killed=killed >= total)
        async with session_factory.begin() as session:
            await upsert_raid_progress(
                session,
                guild_id=guild_id,
                raid_slug=raid.slug,
                difficulty=difficulty,
                bosses_killed=killed,
                bosses_total=total,
                world_rank=(rank.world or None) if rank else None,  # 0: not ranked
                pulls=pulls,
                best_percent=best_percent,
            )
        return "saved"

    return await _run_bulk(
        session_factory,
        kind=SYNC_KIND_RAID_PROGRESS,
        item="guild",
        targets=targets,
        process=process,
        max_consecutive_failures=max_consecutive_failures,
    )


@dataclass(frozen=True)
class _SeasonResult:
    difficulty: RaidDifficulty
    bosses_killed: int
    bosses_total: int
    world_rank: int | None  # as raider.io gives it, so it may reflect later kills
    late_kills: bool  # the guild has kills on this difficulty after the season


async def _season_results(
    client: httpx.AsyncClient,
    identity: tuple[str, str, str],
    profile: RaiderIoGuildRaids,
    raid: Raid,
    season_ends: Sequence[datetime],
) -> list[_SeasonResult | None]:
    """The result of a guild in a raid for each of the given season ends (None: no kill in time).

    One request per difficulty at most, whatever the number of season ends.
    """
    results: list[_SeasonResult | None] = [None] * len(season_ends)
    progress = profile.raid_progression.get(raid.slug)
    if progress is None or progress.total_bosses <= 0:
        return results
    region, realm, name = identity
    all_time = {
        RaidDifficulty.MYTHIC: progress.mythic_bosses_killed,
        RaidDifficulty.HEROIC: progress.heroic_bosses_killed,
        RaidDifficulty.NORMAL: progress.normal_bosses_killed,
    }
    # The hardest difficulty first: the first one with a kill in the season is the result.
    for difficulty in sorted(DIFFICULTY_RANK, key=DIFFICULTY_RANK.__getitem__):
        if all(results):
            break
        if not all_time[difficulty]:
            continue
        kills = await fetch_raid_encounters(
            client,
            region=region,
            realm=realm,
            name=name,
            raid=raid.slug,
            difficulty=difficulty.value,
        )
        rank = profile.raid_rankings.get(raid.slug, {}).get(difficulty.value)
        for index, ends in enumerate(season_ends):
            in_season = sum(1 for at in kills if at is not None and at < ends)
            if results[index] is None and in_season:
                results[index] = _SeasonResult(
                    difficulty=difficulty,
                    bosses_killed=in_season,
                    bosses_total=progress.total_bosses,
                    world_rank=(rank.world or None) if rank else None,  # 0: not ranked
                    late_kills=in_season < len(kills),
                )
    return results


async def backfill_raid_history(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    now: datetime | None = None,
    max_consecutive_failures: int = MAX_CONSECUTIVE_FAILURES,
) -> SyncRun:
    """Add the missing results of FINISHED raids, counting only the kills made within the season.

    Rows that exist are neither asked about nor changed, so it is safe to run again (for a new
    guild, or after failures). One profile request per guild, then one request for every raid
    and difficulty whose kill dates have to be checked.

    The world rank is stored as raider.io gives it now, even when the guild has later kills:
    raider.io has no rank "at the end of the season".
    """
    moment = now or datetime.now(UTC)
    identities = await _tracked_guild_identities(session_factory)
    async with session_factory() as session:
        stored = await list_stored_raids(session)
    targets = [(guild_id, "/".join(identity)) for guild_id, identity in identities.items()]

    async def process(guild_id: int) -> str:
        region, realm, name = identities[guild_id]
        guild_region = parse_region(region)
        missing = [
            raid
            for raid in RAIDS
            if raid.has_ended(guild_region, moment) and raid.slug not in stored.get(guild_id, set())
        ]
        if not missing:
            return "nothing missing"
        profile = await fetch_guild_raids(
            client, region=region, realm=realm, name=name, raids=[raid.slug for raid in missing]
        )
        saved = 0
        for raid in missing:
            [result] = await _season_results(
                client, identities[guild_id], profile, raid, [raid.ends[guild_region]]
            )
            if result is None:
                continue
            async with session_factory.begin() as session:
                await insert_missing_raid_progress(
                    session,
                    guild_id=guild_id,
                    raid_slug=raid.slug,
                    difficulty=result.difficulty,
                    bosses_killed=result.bosses_killed,
                    bosses_total=result.bosses_total,
                    world_rank=result.world_rank,
                )
            saved += 1
        return f"{saved} raids"

    return await _run_bulk(
        session_factory,
        kind=SYNC_KIND_RAID_HISTORY,
        item="guild",
        targets=targets,
        process=process,
        max_consecutive_failures=max_consecutive_failures,
    )


class RecheckAction(StrEnum):
    UPDATE = "update"
    DELETE = "delete"
    KEEP = "keep"  # the row differs from what the old rules give: corrected by hand


@dataclass(frozen=True)
class RecheckChange:
    guild: str
    raid_slug: str
    action: RecheckAction
    stored: str
    expected: str  # what the current rules give


# (difficulty, killed, total, world rank, pulls, best percent)
_RowValues = tuple[str, int, int, int | None, int | None, float | None]


def _row_values(row: GuildRaidProgress) -> _RowValues:
    return (
        row.difficulty,
        row.bosses_killed,
        row.bosses_total,
        row.world_rank,
        row.pulls,
        row.best_percent,
    )


def _result_values(result: _SeasonResult | None) -> _RowValues | None:
    """What a row loaded from this result holds; history has no pulls and best percent."""
    if result is None:
        return None
    return (
        result.difficulty.value,
        result.bosses_killed,
        result.bosses_total,
        result.world_rank,
        None,
        None,
    )


def _describe(values: _RowValues | None) -> str:
    if values is None:
        return "no kills in the season"
    difficulty, killed, total, rank, pulls, best_percent = values
    text = (
        f"{killed}/{total} {LETTER_OF_DIFFICULTY[RaidDifficulty(difficulty)]}, rank {rank or '-'}"
    )
    if pulls is not None:
        text += f", pulls {pulls}"
    if best_percent is not None:
        text += f", best {best_percent}%"
    return text


async def recheck_raid_history(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    apply: bool = False,
    now: datetime | None = None,
    max_consecutive_failures: int = MAX_CONSECUTIVE_FAILURES,
) -> tuple[SyncRun, list[RecheckChange]]:
    """Bring the stored results of FINISHED raids to the current rules, keeping manual edits.

    The rules changed twice: some season ends were wrong (`PREVIOUS_ENDS`), and the world rank
    of a guild with later kills was not stored. A row is rewritten (or deleted, when the guild
    has no kill within the season) only when it is exactly what the old rules give; any other
    difference is reported and left alone. Without `apply` nothing is changed (only the run
    itself is recorded). Missing rows are not added: that is the job of the backfill.
    """
    moment = now or datetime.now(UTC)
    identities = await _tracked_guild_identities(session_factory)
    async with session_factory() as session:
        stored = await list_stored_raids(session)
    targets = [(guild_id, "/".join(identity)) for guild_id, identity in identities.items()]
    changes: list[RecheckChange] = []

    async def process(guild_id: int) -> str:
        region, realm, name = identities[guild_id]
        guild_region = parse_region(region)
        raids = [
            raid
            for raid in RAIDS
            if raid.has_ended(guild_region, moment) and raid.slug in stored.get(guild_id, set())
        ]
        if not raids:
            return "nothing stored"
        profile = await fetch_guild_raids(
            client, region=region, realm=realm, name=name, raids=[raid.slug for raid in raids]
        )
        # Everything is fetched before the transaction: no lock is held during a request.
        expected: dict[str, tuple[_SeasonResult | None, _SeasonResult | None]] = {}
        for raid in raids:
            ends = raid.ends[guild_region]
            previous_ends = PREVIOUS_ENDS.get(raid.slug, {}).get(guild_region, ends)
            before, after = await _season_results(
                client, identities[guild_id], profile, raid, [previous_ends, ends]
            )
            if before is not None and before.late_kills:
                before = replace(before, world_rank=None)  # the old rule of the rank
            expected[raid.slug] = (before, after)

        found: list[RecheckChange] = []
        async with session_factory.begin() as session:
            rows = await lock_guild_raid_progress(session, guild_id=guild_id)
            for raid_slug, (before, after) in expected.items():
                row = rows.get(raid_slug)
                if row is None:  # removed since the start of the run
                    continue
                current = _row_values(row)
                wanted = _result_values(after)
                if current == wanted:
                    continue
                if current != _result_values(before):
                    action = RecheckAction.KEEP
                elif after is None:
                    action = RecheckAction.DELETE
                    if apply:
                        await session.delete(row)
                else:
                    action = RecheckAction.UPDATE
                    if apply:
                        row.difficulty = after.difficulty.value
                        row.bosses_killed = after.bosses_killed
                        row.bosses_total = after.bosses_total
                        row.world_rank = after.world_rank
                found.append(
                    RecheckChange(
                        guild="/".join(identities[guild_id]),
                        raid_slug=raid_slug,
                        action=action,
                        stored=_describe(current),
                        expected=_describe(wanted),
                    )
                )
        changes.extend(found)  # only after the commit: the report matches the database
        return f"{len(found)} differences"

    run = await _run_bulk(
        session_factory,
        kind=SYNC_KIND_RAID_RECHECK,
        item="guild",
        targets=targets,
        process=process,
        max_consecutive_failures=max_consecutive_failures,
    )
    return run, changes


async def sync_season_cutoffs(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    max_consecutive_failures: int = MAX_CONSECUTIVE_FAILURES,
) -> SyncRun:
    """Refresh the top 0.1% and top 1% cutoffs of the current season, one request per region.

    A failed region keeps its previous values (a cutoff moves slowly), so the rankings never lose
    the marker because of one bad night.
    """
    async with session_factory() as session:
        wanted: list[tuple[int, str, str]] = []  # (season id, season slug, region)
        for version in sorted(version.value for version in SYNCABLE_VERSIONS):
            season = await get_current_season(session, game_version=version)
            if season is not None:
                wanted.extend((season.id, season.slug, region.value) for region in Region)
    targets = [(index, f"{slug}/{region}") for index, (_, slug, region) in enumerate(wanted)]

    async def process(index: int) -> str:
        season_id, slug, region = wanted[index]
        cutoffs = await fetch_season_cutoffs(client, season=slug, region=region)
        async with session_factory.begin() as session:
            await upsert_cutoff(
                session,
                season_id=season_id,
                region=region,
                score_p999=cutoffs.top_0_1_percent,
                score_p990=cutoffs.top_1_percent,
            )
        return f"{cutoffs.top_0_1_percent} / {cutoffs.top_1_percent}"

    return await _run_bulk(
        session_factory,
        kind=SYNC_KIND_CUTOFFS,
        item="cutoff",
        targets=targets,
        process=process,
        max_consecutive_failures=max_consecutive_failures,
    )


async def _apply_profile(
    session: AsyncSession, character: Character, profile: RaiderIoCharacterProfile
) -> None:
    """Update a STORED character from its profile. Its identity (realm, name) is not changed."""
    _check_realm_name(profile.realm)
    if profile.name.lower() == character.name.lower():
        character.name = profile.name  # only the capitalization can differ
    character.class_name = profile.class_name or character.class_name
    character.active_spec = profile.active_spec_name or character.active_spec
    guild = await _current_guild(
        session,
        profile,
        game_version=character.game_version,
        region=character.region,
        previous_guild_id=character.guild_id,
    )
    character.guild_id = guild.id if guild is not None else None
    _mark_synced(character)
    await _store_scores(session, character, profile)
