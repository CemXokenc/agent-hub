"""Business logic of the WoW module.

Rule: the service does NOT commit. It only prepares changes in the session.
Whoever calls the service (router, script, worker) controls the transaction,
so several service calls can be combined into a single transaction.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, and_, case, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.constants import (
    CHARACTER_BATCH_SIZE,
    DEFAULT_PAGE_SIZE,
    RENAMED_NAME_PATTERN,
    SYNC_RUNS_DEFAULT_LIMIT,
)
from app.modules.wow.models import (
    Character,
    CharacterScore,
    CharacterScoreHistory,
    Guild,
    Season,
    SeasonCutoff,
    SyncRun,
)
from app.modules.wow.schemas import CharacterCreate, GuildCreate
from app.modules.wow.utils import realm_key

# The columns of the unique indexes defined in models.py. Every upsert names them in
# ON CONFLICT, so "already exists" is decided by the same rule the database enforces
# (version + region + realm + name ignoring case).
GUILD_IDENTITY: list[Any] = [
    Guild.game_version,
    Guild.region,
    Guild.realm_slug,
    func.lower(Guild.name),
]
CHARACTER_IDENTITY: list[Any] = [
    Character.game_version,
    Character.region,
    Character.realm_slug,
    func.lower(Character.name),
]


# Filter for every list of characters and for the sync queue (see RENAMED_NAME_PATTERN).
NOT_RENAMED = ~Character.name.regexp_match(RENAMED_NAME_PATTERN)


async def upsert_guild(session: AsyncSession, data: GuildCreate) -> Guild:
    """Create the guild, or refresh the existing one. Use this with CANONICAL data.

    "Upsert" = insert + update in a single statement. It is safe to re-run the parser and
    safe under concurrent requests (unlike "select first, insert later", where another
    process can slip in between the two steps).

    On conflict the stored name is replaced by the given one: callers pass the spelling
    returned by raider.io, so names converge to the canonical capitalization.
    """
    new_row = insert(Guild).values(**data.model_dump())
    statement = new_row.on_conflict_do_update(
        index_elements=GUILD_IDENTITY,
        # Even when nothing else changes we need DO UPDATE (not DO NOTHING),
        # otherwise RETURNING would not give us the existing row back.
        set_={"name": new_row.excluded.name, "updated_at": func.now()},
    ).returning(Guild)
    result = await session.execute(statement, execution_options={"populate_existing": True})
    return result.scalar_one()


async def track_guilds(session: AsyncSession, guilds: Sequence[GuildCreate]) -> int:
    """Create the given guilds (if missing) and mark all of them as tracked. Returns the count.

    Unlike upsert_guild, an existing guild keeps its stored spelling: the names here come from
    a human-written list, while the stored one may already be the canonical one from raider.io.

    One statement is enough: 5 columns per guild stays far below asyncpg's limit of
    32767 bound parameters even for thousands of guilds.
    """
    unique = {(g.game_version, g.region, g.realm_slug, g.name.lower()): g for g in guilds}
    if not unique:
        return 0
    rows = [{**g.model_dump(), "is_tracked": True} for g in unique.values()]
    statement = (
        insert(Guild)
        .values(rows)
        .on_conflict_do_update(
            index_elements=GUILD_IDENTITY,
            set_={"is_tracked": True, "updated_at": func.now()},
        )
    )
    await session.execute(statement)
    return len(rows)


async def list_guilds(
    session: AsyncSession,
    *,
    game_version: str | None = None,
    tracked: bool | None = None,
    limit: int = DEFAULT_PAGE_SIZE,
    offset: int = 0,
) -> list[Guild]:
    statement = select(Guild)
    if game_version is not None:  # optional filters: None means "do not filter"
        statement = statement.where(Guild.game_version == game_version)
    if tracked is not None:
        statement = statement.where(Guild.is_tracked == tracked)
    result = await session.execute(statement.order_by(Guild.id).limit(limit).offset(offset))
    return list(result.scalars())


async def list_tracked_guilds(
    session: AsyncSession, game_versions: Collection[str] | None = None
) -> list[Guild]:
    """All tracked guilds, no pagination: the sync has to visit every one of them."""
    statement = select(Guild).where(Guild.is_tracked.is_(True))
    if game_versions is not None:
        statement = statement.where(Guild.game_version.in_(game_versions))
    result = await session.execute(statement.order_by(Guild.id))
    return list(result.scalars())


async def get_guild(session: AsyncSession, guild_id: int) -> Guild | None:
    return await session.get(Guild, guild_id)


async def upsert_characters(
    session: AsyncSession, guild_id: int | None, characters: Sequence[CharacterCreate]
) -> int:
    """Bulk upsert: store many characters with a few statements. Returns how many were stored.

    A character is never duplicated and never deleted: if it already exists its class/spec are
    refreshed and it is moved to `guild_id`, EXCEPT when its own profile has already told us its
    guild (synced and not missing). A guild roster may be stale, so it never overrides that.
    Pass `guild_id=None` for guildless characters.
    """
    verified_by_profile = and_(
        Character.last_synced_at.is_not(None), Character.missing_since.is_(None)
    )
    # Postgres refuses an upsert that touches the same row twice in one statement
    # ("cannot affect row a second time"), so drop duplicates inside the batch first.
    unique = {(c.game_version, c.region, c.realm_slug, c.name.lower()): c for c in characters}
    rows = [{**c.model_dump(), "guild_id": guild_id} for c in unique.values()]

    for start in range(0, len(rows), CHARACTER_BATCH_SIZE):
        batch = rows[start : start + CHARACTER_BATCH_SIZE]
        new_rows = insert(Character).values(batch)
        statement = new_rows.on_conflict_do_update(
            index_elements=CHARACTER_IDENTITY,
            set_={
                # `excluded` is the row we tried to insert; Character.x is the row already there.
                "name": new_rows.excluded.name,  # adopt the canonical capitalization
                "guild_id": case(
                    (verified_by_profile, Character.guild_id),
                    else_=new_rows.excluded.guild_id,
                ),
                # coalesce(new, old): a missing value from raider.io must not erase what we know.
                "class_name": func.coalesce(new_rows.excluded.class_name, Character.class_name),
                "active_spec": func.coalesce(new_rows.excluded.active_spec, Character.active_spec),
                "updated_at": func.now(),
            },
        )
        await session.execute(statement)
    return len(rows)


async def list_characters(
    session: AsyncSession,
    *,
    game_version: str | None = None,
    guild_id: int | None = None,
    class_name: str | None = None,
    limit: int = DEFAULT_PAGE_SIZE,
    offset: int = 0,
) -> list[Character]:
    statement = select(Character).where(NOT_RENAMED)
    # Filters are optional: each one is added to the query only when it was provided.
    if game_version is not None:
        statement = statement.where(Character.game_version == game_version)
    if guild_id is not None:
        statement = statement.where(Character.guild_id == guild_id)
    if class_name is not None:
        statement = statement.where(func.lower(Character.class_name) == class_name.lower())
    result = await session.execute(statement.order_by(Character.id).limit(limit).offset(offset))
    return list(result.scalars())


async def list_sync_runs(
    session: AsyncSession, *, limit: int = SYNC_RUNS_DEFAULT_LIMIT
) -> list[SyncRun]:
    """Newest runs first. `id` breaks ties between runs that started at the same instant."""
    result = await session.execute(
        select(SyncRun).order_by(SyncRun.started_at.desc(), SyncRun.id.desc()).limit(limit)
    )
    return list(result.scalars())


async def find_guild(
    session: AsyncSession, *, game_version: str, region: str, realm_slug: str, name: str
) -> Guild | None:
    """Look a guild up by its identity (the name is compared ignoring case)."""
    result = await session.execute(
        select(Guild).where(
            Guild.game_version == game_version,
            Guild.region == region,
            Guild.realm_slug == realm_slug,
            func.lower(Guild.name) == name.lower(),
        )
    )
    return result.scalar_one_or_none()


async def find_character(
    session: AsyncSession, *, game_version: str, region: str, realm_slug: str, name: str
) -> Character | None:
    """Look a character up by its identity (the name is compared ignoring case)."""
    result = await session.execute(
        select(Character).where(
            Character.game_version == game_version,
            Character.region == region,
            Character.realm_slug == realm_slug,
            func.lower(Character.name) == name.lower(),
        ),
        # Re-read the row even if it is already in the session: a bulk upsert changes rows
        # behind the ORM's back, and we must not return a stale copy.
        execution_options={"populate_existing": True},
    )
    return result.scalar_one_or_none()


async def find_guild_by_display_realm(
    session: AsyncSession, *, game_version: str, region: str, realm: str, name: str
) -> Guild | None:
    """Find a guild when the realm is a display name ("Quel'Thalas"), not our stored slug."""
    result = await session.execute(
        select(Guild).where(
            Guild.game_version == game_version,
            Guild.region == region,
            func.lower(Guild.name) == name.lower(),
        )
    )
    wanted = realm_key(realm)
    return next((g for g in result.scalars() if realm_key(g.realm_slug) == wanted), None)


async def list_characters_to_sync(
    session: AsyncSession,
    *,
    game_versions: Collection[str],
    limit: int | None,
    per_guild: int | None = None,
) -> list[Character]:
    """The sync queue (limit=None: all of it): never attempted first, then the longest waiting.

    per_guild caps how many characters of one guild are taken (the first ones of its own queue),
    so a small batch covers every guild instead of the first few. Characters without a guild
    are skipped in that mode. Renamed characters are never queued.
    """
    queue_order = (Character.sync_attempted_at.asc().nulls_first(), Character.id)
    query = select(Character).where(Character.game_version.in_(game_versions), NOT_RENAMED)
    if per_guild is not None:
        position = (
            func.row_number()
            .over(partition_by=Character.guild_id, order_by=queue_order)
            .label("position")
        )
        ranked = (
            select(Character.id, position)
            .where(
                Character.game_version.in_(game_versions),
                Character.guild_id.is_not(None),
                NOT_RENAMED,
            )
            .subquery()
        )
        query = query.join(ranked, ranked.c.id == Character.id).where(
            ranked.c.position <= per_guild
        )
    result = await session.execute(query.order_by(*queue_order).limit(limit))
    return list(result.scalars())


@dataclass(frozen=True)
class CharacterGap:
    total: int
    examples: list[Character]


@dataclass(frozen=True)
class CharacterGaps:
    never_attempted: CharacterGap
    stale: CharacterGap
    missing: CharacterGap


async def find_character_gaps(
    session: AsyncSession,
    *,
    game_versions: Collection[str],
    stale_before: datetime,
    examples_limit: int,
) -> CharacterGaps:
    """Characters of the sync queue whose data did not arrive. Read-only.

    never_attempted: added before `stale_before` and never taken from the queue.
    stale: attempted, not missing, but no successful sync since `stale_before` (or never one).
    Private profiles end up here too: the stored columns do not tell them from failures.
    missing: raider.io does not know the character, however long ago it said so.

    A character without a score row is not a gap: none is stored when all scores are zero.
    """
    # A character never synced successfully counts from the day it was added.
    fresh_as_of = func.coalesce(Character.last_synced_at, Character.created_at)

    async def gap(*conditions: ColumnElement[bool]) -> CharacterGap:
        where = (Character.game_version.in_(game_versions), NOT_RENAMED, *conditions)
        total = await session.scalar(select(func.count()).select_from(Character).where(*where))
        examples = await session.scalars(
            select(Character)
            .where(*where)
            .order_by(Character.last_synced_at.asc().nulls_first(), Character.id)
            .limit(examples_limit)
        )
        return CharacterGap(total=total or 0, examples=list(examples))

    return CharacterGaps(
        never_attempted=await gap(
            Character.sync_attempted_at.is_(None), Character.created_at < stale_before
        ),
        stale=await gap(
            Character.sync_attempted_at.is_not(None),
            Character.missing_since.is_(None),
            fresh_as_of < stale_before,
        ),
        missing=await gap(Character.missing_since.is_not(None)),
    )


async def get_current_season(session: AsyncSession, *, game_version: str) -> Season | None:
    """The newest season registered for the game version (the last one raider.io mentioned)."""
    return await session.scalar(
        select(Season)
        .where(Season.game_version == game_version)
        .order_by(Season.id.desc())
        .limit(1)
    )


async def get_season(session: AsyncSession, *, game_version: str, slug: str) -> Season | None:
    return await session.scalar(
        select(Season).where(Season.game_version == game_version, Season.slug == slug)
    )


async def upsert_cutoff(
    session: AsyncSession, *, season_id: int, region: str, score_p999: float, score_p990: float
) -> None:
    """Store the cutoffs of a region, replacing the previous values."""
    statement = insert(SeasonCutoff).values(
        season_id=season_id, region=region, score_p999=score_p999, score_p990=score_p990
    )
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[SeasonCutoff.season_id, SeasonCutoff.region],
            set_={
                "score_p999": statement.excluded.score_p999,
                "score_p990": statement.excluded.score_p990,
                "updated_at": func.now(),
            },
        )
    )


async def get_or_create_season(session: AsyncSession, *, game_version: str, slug: str) -> int:
    """Return the id of the season, registering it the first time it is seen."""
    query = select(Season.id).where(Season.game_version == game_version, Season.slug == slug)
    season_id = await session.scalar(query)
    if season_id is None:
        await session.execute(
            insert(Season)
            .values(game_version=game_version, slug=slug)
            .on_conflict_do_nothing(index_elements=[Season.game_version, Season.slug])
        )
        season_id = (await session.execute(query)).scalar_one()
    return season_id


async def record_scores(
    session: AsyncSession, *, character_id: int, season_id: int, scores: dict[str, float]
) -> bool:
    """Store the current scores and add a history snapshot, but only if something changed.

    A character without any score yet gets no rows. Returns True if something was written.
    """
    current = await session.get(CharacterScore, (character_id, season_id))
    if current is None:
        if not any(scores.values()):
            return False
        session.add(CharacterScore(character_id=character_id, season_id=season_id, **scores))
    else:
        if all(getattr(current, column) == value for column, value in scores.items()):
            return False
        for column, value in scores.items():
            setattr(current, column, value)
    session.add(CharacterScoreHistory(character_id=character_id, season_id=season_id, **scores))
    await session.flush()
    return True


@dataclass(frozen=True)
class EnsureResult:
    created: int  # characters that did not exist and were added
    existing: int  # characters that were already in the database (left untouched)
    duplicates_in_input: int  # repeated entries inside the given list itself


async def ensure_characters(
    session: AsyncSession, characters: Sequence[CharacterCreate]
) -> EnsureResult:
    """Make sure the given characters exist. Existing ones are NOT modified in any way.

    This is the safe way to import a hand-written list: a character that is already known
    (for example because it was found in a guild roster) keeps its guild, class and spelling;
    only truly new characters are inserted, as guildless. Nothing is ever duplicated.
    """
    unique = {(c.game_version, c.region, c.realm_slug, c.name.lower()): c for c in characters}
    rows = [c.model_dump() for c in unique.values()]

    created = 0
    for start in range(0, len(rows), CHARACTER_BATCH_SIZE):
        statement = (
            insert(Character)
            .values(rows[start : start + CHARACTER_BATCH_SIZE])
            .on_conflict_do_nothing(index_elements=CHARACTER_IDENTITY)
            .returning(Character.id)  # only rows that were really inserted come back
        )
        created += len((await session.execute(statement)).all())
    return EnsureResult(
        created=created,
        existing=len(rows) - created,
        duplicates_in_input=len(characters) - len(rows),
    )
