from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.models import Guild
from app.modules.wow.schemas import GuildCreate
from app.modules.wow.service import list_guilds, list_tracked_guilds, track_guilds, upsert_guild


def guild(name: str) -> GuildCreate:
    return GuildCreate(region="eu", realm_slug="hellscream", name=name)


async def test_new_guilds_are_not_tracked_by_default(session: AsyncSession) -> None:
    created = await upsert_guild(session, guild("Plain"))
    await session.commit()

    assert created.is_tracked is False
    assert created.last_synced_at is None


async def test_track_guilds_creates_and_marks(session: AsyncSession) -> None:
    assert await track_guilds(session, [guild("A"), guild("B")]) == 2
    await session.commit()

    assert [g.name for g in await list_tracked_guilds(session)] == ["A", "B"]


async def test_track_guilds_marks_existing_untracked_guild(session: AsyncSession) -> None:
    await upsert_guild(session, guild("Old"))
    await session.commit()

    await track_guilds(session, [guild("Old")])
    await session.commit()

    tracked = await list_tracked_guilds(session)
    assert [g.name for g in tracked] == ["Old"]


async def test_track_guilds_is_idempotent_and_handles_duplicates(session: AsyncSession) -> None:
    await track_guilds(session, [guild("A"), guild("A")])  # duplicate inside one batch
    await track_guilds(session, [guild("A")])  # and again in a second run
    await session.commit()

    total = await session.scalar(select(func.count()).select_from(Guild))
    assert total == 1


async def test_track_guilds_with_empty_list(session: AsyncSession) -> None:
    assert await track_guilds(session, []) == 0


async def test_list_guilds_tracked_filter(session: AsyncSession) -> None:
    await upsert_guild(session, guild("Untracked"))
    await track_guilds(session, [guild("Tracked")])
    await session.commit()

    assert {g.name for g in await list_guilds(session)} == {"Untracked", "Tracked"}
    assert [g.name for g in await list_guilds(session, tracked=True)] == ["Tracked"]
    assert [g.name for g in await list_guilds(session, tracked=False)] == ["Untracked"]
