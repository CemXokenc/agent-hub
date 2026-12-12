from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.models import Guild
from app.modules.wow.schemas import GuildCreate
from app.modules.wow.service import upsert_guild


async def test_upsert_is_idempotent(session: AsyncSession) -> None:
    data = GuildCreate(region="eu", realm_slug="hellscream", name="Grim")

    first = await upsert_guild(session, data)
    second = await upsert_guild(session, data)
    await session.commit()

    assert first.id == second.id  # the same row, not a duplicate
    total = await session.scalar(select(func.count()).select_from(Guild))
    assert total == 1
