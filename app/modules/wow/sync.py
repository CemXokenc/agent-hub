"""Sync use cases: raider.io -> our database.

This is orchestration: it connects the integration (raider.io) with the service (database).
It lives in its own file so that the CLI scripts today and the background worker tomorrow
call exactly the same code.

Transaction rules differ per function (see each docstring):
  * sync_guild / sync_known_guild do NOT commit, the caller owns the transaction;
  * sync_tracked_guilds opens its own transactions, because it has to commit guild by guild.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.integrations.raider_io import (
    RaiderIoError,
    RaiderIoGuild,
    fetch_character,
    fetch_guild,
)
from app.modules.wow.game_versions import DEFAULT_VERSION, SYNCABLE_VERSIONS, ensure_syncable
from app.modules.wow.models import Character, Guild, SyncRun, SyncStatus
from app.modules.wow.regions import parse_region
from app.modules.wow.schemas import CharacterCreate, GuildCreate
from app.modules.wow.service import (
    find_character,
    find_guild,
    list_tracked_guilds,
    upsert_characters,
    upsert_guild,
)
from app.modules.wow.utils import normalize_realm_slug

logger = logging.getLogger(__name__)

SYNC_KIND_GUILDS = "guilds"


@dataclass(frozen=True)
class SyncResult:
    guild: Guild
    characters_saved: int


def _characters_from_profile(
    game_version: str, region: str, profile: RaiderIoGuild
) -> list[CharacterCreate]:
    """Translate raider.io's shape into our own schema; this is the anti-corruption boundary."""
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
    RaiderIoError.
    """
    ensure_syncable(game_version)
    region = parse_region(region).value
    profile = await fetch_character(client, region=region, realm=realm, name=name)

    # Identity comes from raider.io's canonical realm and name, not from what was typed, so
    # "mdsl" on "tarren mill" finds the same row as "Mdsl" on "Tarren Mill".
    realm_slug = normalize_realm_slug(profile.realm)
    existing = await find_character(
        session, game_version=game_version, region=region, realm_slug=realm_slug, name=profile.name
    )

    guild: Guild | None = None
    if profile.guild is not None:
        guild = await find_guild(
            session,
            game_version=game_version,
            region=region,
            realm_slug=normalize_realm_slug(profile.guild.realm),
            name=profile.guild.name,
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
        run.guilds_ok = progress.ok
        run.guilds_failed = progress.failed
        run.error = progress.error
        run.details = progress.failures
        return run


async def sync_tracked_guilds(
    session_factory: async_sessionmaker[AsyncSession],
    client: httpx.AsyncClient,
    *,
    max_consecutive_failures: int = 10,
) -> SyncRun:
    """Sync every tracked guild and record the outcome in a `sync_runs` row.

    Design (all of it fixes weaknesses of the old script):
      * every guild is saved in its OWN transaction: one bad guild never rolls back the others;
      * a failed guild keeps its previously stored members, because we never delete anything;
      * after `max_consecutive_failures` failures in a row we assume raider.io is down and abort
        instead of spending hours on retries (the idea comes from the old bot);
      * the run row is committed at the start, so a crash is visible as a stale "running" row,
        and it is always finalized, even when something unexpected blows up.
    """
    async with session_factory.begin() as session:
        syncable = [version.value for version in SYNCABLE_VERSIONS]
        guilds = await list_tracked_guilds(session, game_versions=syncable)
        # Keep plain tuples: ORM objects must not be used after their session is gone.
        targets = [(g.id, g.region, g.realm_slug, g.name) for g in guilds]
        run = SyncRun(
            kind=SYNC_KIND_GUILDS, status=SyncStatus.RUNNING.value, guilds_total=len(targets)
        )
        session.add(run)
        await session.flush()  # assigns run.id without committing yet
        run_id = run.id
    logger.info("Sync run %d started: %d tracked guilds", run_id, len(targets))

    progress = _Progress()
    try:
        for guild_id, region, realm, name in targets:
            label = f"{region}/{realm}/{name}"
            try:
                async with session_factory.begin() as session:
                    guild = await session.get(Guild, guild_id)
                    if guild is None:  # deleted since the run started
                        continue
                    saved = await sync_known_guild(session, client, guild)
            except (RaiderIoError, ValidationError) as error:
                progress.failed += 1
                progress.consecutive_failures += 1
                progress.failures.append(
                    {"guild_id": guild_id, "guild": label, "error": str(error)[:500]}
                )
                logger.warning("Guild %s failed: %s", label, error)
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
                logger.info("Guild %s synced (%d characters)", label, saved)
    except (Exception, asyncio.CancelledError) as error:
        progress.error = f"Unexpected error: {error!r}"
        await _finish_run(session_factory, run_id, progress)
        raise

    run = await _finish_run(session_factory, run_id, progress)
    logger.info(
        "Sync run %d finished: %s (%d ok, %d failed)",
        run.id,
        run.status,
        run.guilds_ok,
        run.guilds_failed,
    )
    return run
