"""Raid progress of guilds: storing it (used by the sync) and ranking it (used by the API).

Service layer: never commits.
"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.models import Guild, GuildRaidProgress
from app.modules.wow.raids import DIFFICULTY_RANK, RaidDifficulty


@dataclass(frozen=True)
class RaidProgressEntry:
    guild_name: str
    region: str
    realm_slug: str
    difficulty: str
    bosses_killed: int
    bosses_total: int
    world_rank: int | None
    pulls: int | None
    best_percent: float | None


@dataclass(frozen=True)
class RaidProgressList:
    total: int  # guilds with progress in the raid, before the limit
    updated_at: datetime | None  # when the data was refreshed last; None: never
    entries: list[RaidProgressEntry]


async def upsert_raid_progress(
    session: AsyncSession,
    *,
    guild_id: int,
    raid_slug: str,
    difficulty: RaidDifficulty,
    bosses_killed: int,
    bosses_total: int,
    world_rank: int | None,
    pulls: int | None,
    best_percent: float | None,
) -> None:
    """Store the progress of a guild in a raid, replacing the previous one."""
    values = {
        "difficulty": difficulty.value,
        "bosses_killed": bosses_killed,
        "bosses_total": bosses_total,
        "world_rank": world_rank,
        "pulls": pulls,
        "best_percent": best_percent,
    }
    statement = insert(GuildRaidProgress).values(guild_id=guild_id, raid_slug=raid_slug, **values)
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[GuildRaidProgress.guild_id, GuildRaidProgress.raid_slug],
            set_={**values, "updated_at": func.now()},
        )
    )


async def insert_missing_raid_progress(
    session: AsyncSession,
    *,
    guild_id: int,
    raid_slug: str,
    difficulty: RaidDifficulty,
    bosses_killed: int,
    bosses_total: int,
    world_rank: int | None,
) -> None:
    """Store the result of a finished raid. A row that is already there is never changed."""
    statement = insert(GuildRaidProgress).values(
        guild_id=guild_id,
        raid_slug=raid_slug,
        difficulty=difficulty.value,
        bosses_killed=bosses_killed,
        bosses_total=bosses_total,
        world_rank=world_rank,
    )
    await session.execute(
        statement.on_conflict_do_nothing(
            index_elements=[GuildRaidProgress.guild_id, GuildRaidProgress.raid_slug]
        )
    )


async def list_stored_raids(session: AsyncSession) -> dict[int, set[str]]:
    """Guild id -> slugs of the raids it already has a row for."""
    rows = await session.execute(select(GuildRaidProgress.guild_id, GuildRaidProgress.raid_slug))
    stored: dict[int, set[str]] = {}
    for guild_id, raid_slug in rows:
        stored.setdefault(guild_id, set()).add(raid_slug)
    return stored


async def lock_guild_raid_progress(
    session: AsyncSession, *, guild_id: int
) -> dict[str, GuildRaidProgress]:
    """Raid slug -> row of one guild, locked until the end of the transaction."""
    rows = await session.scalars(
        select(GuildRaidProgress).where(GuildRaidProgress.guild_id == guild_id).with_for_update()
    )
    return {row.raid_slug: row for row in rows}


async def list_raid_progress(
    session: AsyncSession, *, raid_slug: str, limit: int
) -> RaidProgressList:
    """The ranking of a raid: mythic before heroic before normal, then more bosses, then rank."""
    difficulty_order = case(
        {difficulty.value: place for difficulty, place in DIFFICULTY_RANK.items()},
        value=GuildRaidProgress.difficulty,
        else_=len(DIFFICULTY_RANK),
    )
    statement = (
        select(
            Guild.name,
            Guild.region,
            Guild.realm_slug,
            GuildRaidProgress.difficulty,
            GuildRaidProgress.bosses_killed,
            GuildRaidProgress.bosses_total,
            GuildRaidProgress.world_rank,
            GuildRaidProgress.pulls,
            GuildRaidProgress.best_percent,
            func.count().over().label("total"),
        )
        .join(Guild, Guild.id == GuildRaidProgress.guild_id)
        .where(GuildRaidProgress.raid_slug == raid_slug)
        .order_by(
            difficulty_order,
            GuildRaidProgress.bosses_killed.desc(),
            GuildRaidProgress.world_rank.asc().nulls_last(),
            func.lower(Guild.name),
            Guild.id,
        )
        .limit(limit)
    )
    rows = (await session.execute(statement)).all()
    updated_at = await session.scalar(
        select(func.max(GuildRaidProgress.updated_at)).where(
            GuildRaidProgress.raid_slug == raid_slug
        )
    )
    entries = [
        RaidProgressEntry(
            guild_name=row.name,
            region=row.region,
            realm_slug=row.realm_slug,
            difficulty=row.difficulty,
            bosses_killed=row.bosses_killed,
            bosses_total=row.bosses_total,
            world_rank=row.world_rank,
            pulls=row.pulls,
            best_percent=row.best_percent,
        )
        for row in rows
    ]
    return RaidProgressList(
        total=rows[0].total if rows else 0, updated_at=updated_at, entries=entries
    )
