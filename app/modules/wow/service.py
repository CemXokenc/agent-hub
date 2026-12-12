"""Business logic of the WoW module.

Rule: the service does NOT commit. It only prepares changes in the session.
Whoever calls the service (router, script, worker) controls the transaction,
so several service calls can be combined into a single transaction.
"""

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.models import Guild
from app.modules.wow.schemas import GuildCreate


async def upsert_guild(session: AsyncSession, data: GuildCreate) -> Guild:
    """Create the guild, or just bump `updated_at` if it already exists.

    "Upsert" = insert + update in a single statement. It is safe to re-run the parser and
    safe under concurrent requests (unlike "select first, insert later", where another
    process can slip in between the two steps).
    """
    statement = (
        insert(Guild)
        .values(**data.model_dump())
        .on_conflict_do_update(
            index_elements=[Guild.region, Guild.realm_slug, Guild.name],
            # Even when there is nothing to change we need DO UPDATE (not DO NOTHING),
            # otherwise RETURNING would not give us the existing row back.
            set_={"updated_at": func.now()},
        )
        .returning(Guild)
    )
    result = await session.execute(statement, execution_options={"populate_existing": True})
    return result.scalar_one()


async def list_guilds(session: AsyncSession, *, limit: int = 50, offset: int = 0) -> list[Guild]:
    result = await session.execute(select(Guild).order_by(Guild.id).limit(limit).offset(offset))
    return list(result.scalars())


async def get_guild(session: AsyncSession, guild_id: int) -> Guild | None:
    return await session.get(Guild, guild_id)
