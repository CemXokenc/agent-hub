"""Database service of WoW Forever progress. No commits: the caller owns the transaction."""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.raider_io import RaiderIoKill, RaiderIoLiveBoss
from app.integrations.warcraftlogs import Pull, Zone
from app.modules.wow.constants import (
    FOREVER_FIRST_TIER,
    FOREVER_FIRST_TIER_SLUG,
    FOREVER_RAID_TIERS,
    FOREVER_RAID_TITLE_MAX_LENGTH,
    FOREVER_RAID_TITLES,
    FOREVER_SAME_PULL_SECONDS,
    FOREVER_SKIPPED_ZONES,
)
from app.modules.wow.game_versions import GameVersion
from app.modules.wow.models import (
    ForeverBoss,
    ForeverBossWclId,
    ForeverPull,
    ForeverRaid,
    ForeverRank,
    ForeverTier,
    Guild,
    GuildBossProgress,
)

logger = logging.getLogger(__name__)


class ForeverTierNotFoundError(Exception):
    """No raid belongs to the asked tier."""


class ForeverRaidNotFoundError(Exception):
    """No stored raid has this name."""


@dataclass(frozen=True)
class Raid:
    id: int
    name: str
    short_name: str
    bosses: int


@dataclass(frozen=True)
class ProgressRow:
    guild: Guild
    kills: list[int]  # per raid, in the order of the raids
    reached: list[datetime | None]  # per raid: when that number of kills was reached
    world_rank: int | None
    pulls: int
    pulls_incomplete: bool  # a killed boss has no pull data, so `pulls` is too small
    cleared: bool  # every boss of every raid of the tier is killed


@dataclass(frozen=True)
class Progress:
    tier: int | None  # the shown tier; None: no raid has a tier yet
    tiers: list[int]  # every tier that has a raid
    raids: list[Raid]
    rows: list[ProgressRow]
    total: int
    updated_at: datetime | None


def order_key(
    kills: Sequence[int], reached: Sequence[datetime | None], name: str
) -> tuple[tuple[tuple[int, float], ...], str]:
    """Raid by raid in the order of the columns: more kills, then who got them first.

    The name settles a full tie.
    """
    raids = tuple(
        (-killed, float("inf") if at is None else at.timestamp())
        for killed, at in zip(kills, reached, strict=True)
    )
    return raids, name.lower()


def is_cleared(kills: Sequence[int], raids: Sequence[Raid]) -> bool:
    """Every boss of the given raids (one tier) is killed."""
    return bool(raids) and all(
        killed >= raid.bosses for killed, raid in zip(kills, raids, strict=True)
    )


def _title(name: str) -> str:
    initials = "".join(word[0] for word in name.split()).upper()
    return FOREVER_RAID_TITLES.get(name, initials)[:FOREVER_RAID_TITLE_MAX_LENGTH]


def default_tier(tiers: Sequence[int], killed_in: set[int]) -> int | None:
    """The newest tier somebody has a kill in, so a tier published early is not shown first."""
    if not tiers:
        return None
    return max((tier for tier in tiers if tier in killed_in), default=min(tiers))


async def _add_tier(session: AsyncSession, number: int) -> None:
    """Make sure the tier is stored; a stored one is not changed."""
    slug = FOREVER_FIRST_TIER_SLUG if number == FOREVER_FIRST_TIER else None
    await session.execute(
        insert(ForeverTier).values(number=number, raiderio_slug=slug).on_conflict_do_nothing()
    )


async def list_tiers(session: AsyncSession) -> list[ForeverTier]:
    return list(await session.scalars(select(ForeverTier).order_by(ForeverTier.number)))


async def list_raids(session: AsyncSession) -> list[ForeverRaid]:
    return list(await session.scalars(select(ForeverRaid).order_by(ForeverRaid.position)))


async def list_tier_slugs(session: AsyncSession) -> list[str]:
    """The raider.io slugs to ask for, the oldest tier first."""
    tiers = await list_tiers(session)
    if not tiers:  # no raid is stored yet: the first tier is still known
        return [FOREVER_FIRST_TIER_SLUG]
    return [tier.raiderio_slug for tier in tiers if tier.raiderio_slug]


async def set_raid_tier(session: AsyncSession, name: str, tier: int | None) -> None:
    raid = await session.scalar(select(ForeverRaid).where(ForeverRaid.name == name))
    if raid is None:
        raise ForeverRaidNotFoundError(f"No raid named {name!r}")
    if tier is not None:
        await _add_tier(session, tier)
    raid.tier = tier
    await session.flush()


async def set_tier_slug(session: AsyncSession, number: int, slug: str | None) -> None:
    await _add_tier(session, number)
    tier = await session.get_one(ForeverTier, number)
    tier.raiderio_slug = slug
    await session.flush()


async def save_zones(session: AsyncSession, zones: Sequence[Zone]) -> None:
    """Add the raids and bosses that are new. Zones with one name are one raid."""
    order = list(FOREVER_RAID_TITLES)
    wanted = [z for z in zones if not any(part in z.name for part in FOREVER_SKIPPED_ZONES)]
    wanted.sort(key=lambda z: (order.index(z.name) if z.name in order else len(order), z.id))
    raids = {raid.name: raid for raid in await session.scalars(select(ForeverRaid))}
    bosses = {(b.raid_id, b.name): b for b in await session.scalars(select(ForeverBoss))}
    known_ids = set(await session.scalars(select(ForeverBossWclId.wcl_id)))
    for zone in wanted:
        if not zone.encounters:
            continue
        raid = raids.get(zone.name)
        if raid is None:
            position = max((r.position for r in raids.values()), default=0) + 1
            tier = FOREVER_RAID_TIERS.get(zone.name)
            if tier is None:
                logger.warning("New Forever raid without a tier: %s", zone.name)
            else:
                await _add_tier(session, tier)
            raid = ForeverRaid(
                name=zone.name, short_name=_title(zone.name), position=position, tier=tier
            )
            session.add(raid)
            await session.flush()
            raids[zone.name] = raid
        for encounter in zone.encounters:
            boss = bosses.get((raid.id, encounter.name))
            if boss is None:
                boss = ForeverBoss(raid_id=raid.id, name=encounter.name)
                session.add(boss)
                await session.flush()
                bosses[raid.id, encounter.name] = boss
            if encounter.id not in known_ids:
                session.add(ForeverBossWclId(wcl_id=encounter.id, boss_id=boss.id))
                known_ids.add(encounter.id)
    await session.flush()


async def save_pulls(session: AsyncSession, guild_id: int, pulls: Sequence[Pull]) -> int:
    """Store the pulls of known raid bosses that are not stored yet. Returns how many."""
    rows = await session.execute(select(ForeverBossWclId.wcl_id, ForeverBossWclId.boss_id))
    boss_of = {wcl_id: boss_id for wcl_id, boss_id in rows}
    stored: dict[int, list[ForeverPull]] = {}
    for row in await session.scalars(select(ForeverPull).where(ForeverPull.guild_id == guild_id)):
        stored.setdefault(row.boss_id, []).append(row)

    window = timedelta(seconds=FOREVER_SAME_PULL_SECONDS)
    added = 0
    for pull in sorted(pulls, key=lambda p: p.started_at):
        boss_id = boss_of.get(pull.encounter_id)
        if boss_id is None:  # a dungeon boss
            continue
        of_boss = stored.setdefault(boss_id, [])
        same = next((p for p in of_boss if abs(p.started_at - pull.started_at) < window), None)
        if same is not None:
            same.is_kill = same.is_kill or pull.is_kill
            continue
        row = ForeverPull(
            guild_id=guild_id,
            boss_id=boss_id,
            started_at=pull.started_at,
            is_kill=pull.is_kill,
            boss_percent=pull.boss_percent,
        )
        session.add(row)
        of_boss.append(row)
        added += 1
    await session.flush()
    return added


async def save_boss_progress(
    session: AsyncSession,
    guild_id: int,
    bosses: Sequence[RaiderIoLiveBoss],
    kill_times: Mapping[int, datetime],
) -> tuple[int, list[str]]:
    """Store the bosses raider.io has a kill or pulls for.

    Returns how many, and the names of the bosses that are not in our raids. A later answer
    with less data never erases a kill or a pull count.
    """
    id_rows = await session.execute(select(ForeverBossWclId.wcl_id, ForeverBossWclId.boss_id))
    by_id = {wcl_id: boss_id for wcl_id, boss_id in id_rows}
    name_rows = await session.execute(select(ForeverBoss.name, ForeverBoss.id))
    by_name = {name: boss_id for name, boss_id in name_rows}

    stored = 0
    unknown: list[str] = []
    for found in bosses:
        if not found.is_defeated and not found.pull_count:
            continue
        # The ids are the same as in the logs, except for some bosses (Onyxia).
        boss_id = by_id.get(found.boss.wow_encounter_id) or by_name.get(found.boss.name)
        if boss_id is None:
            unknown.append(found.boss.name)
            continue
        killed_at = None
        if found.is_defeated:
            # The column is also the "killed" flag, so a kill without a date gets the sync time.
            killed_at = kill_times.get(found.boss.wow_encounter_id) or datetime.now(UTC)
        statement = insert(GuildBossProgress).values(
            guild_id=guild_id,
            boss_id=boss_id,
            killed_at=killed_at,
            pulls=found.pull_count or None,
            best_percent=found.best_percent if found.pull_count else None,
        )
        table = GuildBossProgress.__table__.c
        new = statement.excluded
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[table.guild_id, table.boss_id],
                set_={
                    "killed_at": func.coalesce(table.killed_at, new.killed_at),
                    "pulls": func.coalesce(new.pulls, table.pulls),
                    "best_percent": func.least(table.best_percent, new.best_percent),
                },
            )
        )
        stored += 1
    return stored, unknown


async def save_kills(
    session: AsyncSession, guild_id: int, kills: Sequence[RaiderIoKill]
) -> list[str]:
    """Store the kills the guild profile of raider.io lists: no pull counts there.

    Returns the names of the bosses that are not in our raids. A stored kill and pulls stay.
    """
    rows = await session.execute(select(ForeverBoss.name, ForeverBoss.id))
    by_name = {name: boss_id for name, boss_id in rows}

    unknown: list[str] = []
    for kill in kills:
        boss_id = by_name.get(kill.name)
        if boss_id is None:
            unknown.append(kill.name)
            continue
        statement = insert(GuildBossProgress).values(
            guild_id=guild_id,
            boss_id=boss_id,
            # The column is also the "killed" flag, so a kill without a date gets the sync time.
            killed_at=kill.defeated_at or datetime.now(UTC),
        )
        table = GuildBossProgress.__table__.c
        await session.execute(
            statement.on_conflict_do_update(
                index_elements=[table.guild_id, table.boss_id],
                set_={"killed_at": func.coalesce(table.killed_at, statement.excluded.killed_at)},
            )
        )
    return unknown


async def list_fully_covered_guild_ids(session: AsyncSession) -> set[int]:
    """Guilds for which raider.io has a kill and a pull count of every boss we know."""
    total = await session.scalar(select(func.count()).select_from(ForeverBoss))
    if not total:
        return set()
    statement = (
        select(GuildBossProgress.guild_id)
        .where(GuildBossProgress.killed_at.is_not(None), GuildBossProgress.pulls > 0)
        .group_by(GuildBossProgress.guild_id)
        .having(func.count() == total)
    )
    return set(await session.scalars(statement))


async def save_rank(
    session: AsyncSession, guild_id: int, slug: str, world_rank: int | None
) -> None:
    statement = insert(ForeverRank).values(
        guild_id=guild_id, raiderio_slug=slug, world_rank=world_rank
    )
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=[ForeverRank.guild_id, ForeverRank.raiderio_slug],
            set_={"world_rank": world_rank, "updated_at": func.now()},
        )
    )


async def forget_watermarks(session: AsyncSession) -> None:
    """Make the next runs read all reports again (catches logs uploaded very late)."""
    await session.execute(update(Guild).values(wcl_synced_until=None))


async def list_guilds_for_logs(session: AsyncSession) -> list[Guild]:
    """Tracked Forever guilds, the longest unread first."""
    statement = (
        select(Guild)
        .where(Guild.game_version == GameVersion.FOREVER.value, Guild.is_tracked.is_(True))
        .order_by(Guild.wcl_synced_until.asc().nulls_first(), Guild.id)
    )
    return list(await session.scalars(statement))


async def _boss_progress(
    session: AsyncSession,
) -> dict[tuple[int, int], tuple[datetime | None, int]]:
    """(guild, boss) -> (first kill, pulls up to it).

    The earliest known kill counts; for the pulls raider.io wins over the logs.
    """
    first_kill = (
        select(
            ForeverPull.guild_id,
            ForeverPull.boss_id,
            func.min(ForeverPull.started_at).filter(ForeverPull.is_kill).label("killed_at"),
        )
        .group_by(ForeverPull.guild_id, ForeverPull.boss_id)
        .subquery()
    )
    statement = (
        select(
            ForeverPull.guild_id,
            ForeverPull.boss_id,
            first_kill.c.killed_at,
            func.count().filter(
                first_kill.c.killed_at.is_(None)
                | (ForeverPull.started_at <= first_kill.c.killed_at)
            ),
        )
        .join(
            first_kill,
            (first_kill.c.guild_id == ForeverPull.guild_id)
            & (first_kill.c.boss_id == ForeverPull.boss_id),
        )
        .group_by(ForeverPull.guild_id, ForeverPull.boss_id, first_kill.c.killed_at)
    )
    found = {
        (guild_id, boss_id): (killed_at, pulls)
        for guild_id, boss_id, killed_at, pulls in await session.execute(statement)
    }
    for row in await session.scalars(select(GuildBossProgress)):
        logged, pulls = found.get((row.guild_id, row.boss_id), (None, 0))
        known = [at for at in (logged, row.killed_at) if at is not None]
        found[row.guild_id, row.boss_id] = (min(known, default=None), row.pulls or pulls)
    return found


async def get_progress(
    session: AsyncSession, *, limit: int, offset: int, tier: int | None = None
) -> Progress:
    """Every Forever guild in one tier, ordered by `order_key`.

    Without `tier`: `default_tier`. Raises ForeverTierNotFoundError for a tier without raids.
    """
    boss_rows = await session.execute(select(ForeverBoss.id, ForeverBoss.raid_id))
    raid_of = {boss_id: raid_id for boss_id, raid_id in boss_rows}
    stored = await list_raids(session)
    tier_of = {raid.id: raid.tier for raid in stored}
    tiers = sorted({raid.tier for raid in stored if raid.tier is not None})
    progress = await _boss_progress(session)
    if tier is None:
        killed_in = {tier_of[raid_of[boss]] for (_, boss), (at, _) in progress.items() if at}
        tier = default_tier(tiers, {t for t in killed_in if t is not None})
    elif tier not in tiers:
        raise ForeverTierNotFoundError(f"Unknown Forever tier: {tier}")
    raids = [
        Raid(r.id, r.name, r.short_name, sum(raid == r.id for raid in raid_of.values()))
        for r in stored
        if tier is not None and r.tier == tier
    ]
    shown = {raid.id for raid in raids}

    per_guild: dict[int, list[tuple[int, datetime | None, int]]] = {}
    for (guild_id, boss_id), (killed_at, pulls) in progress.items():
        if raid_of[boss_id] in shown:
            per_guild.setdefault(guild_id, []).append((raid_of[boss_id], killed_at, pulls))

    guilds = await session.scalars(
        select(Guild).where(Guild.game_version == GameVersion.FOREVER.value)
    )
    rank_rows = await session.execute(
        select(ForeverRank.guild_id, ForeverRank.world_rank)
        .join(ForeverTier, ForeverTier.raiderio_slug == ForeverRank.raiderio_slug)
        .where(ForeverTier.number == tier)
    )
    ranks = {guild_id: rank for guild_id, rank in rank_rows}
    rows = []
    for guild in guilds:
        bosses = per_guild.get(guild.id, [])
        times = [[at for raid, at, _ in bosses if raid == r.id and at] for r in raids]
        kills = [len(of_raid) for of_raid in times]
        rows.append(
            ProgressRow(
                guild=guild,
                kills=kills,
                reached=[max(of_raid, default=None) for of_raid in times],
                world_rank=ranks.get(guild.id),
                pulls=sum(pulls for _, _, pulls in bosses),
                pulls_incomplete=any(at and not pulls for _, at, pulls in bosses),
                cleared=is_cleared(kills, raids),
            )
        )
    rows.sort(key=lambda row: order_key(row.kills, row.reached, row.guild.name))
    updated_at = await session.scalar(select(func.max(ForeverRank.updated_at)))
    return Progress(tier, tiers, raids, rows[offset : offset + limit], len(rows), updated_at)
