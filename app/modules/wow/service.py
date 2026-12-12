"""Business logic of the WoW module.

Rule: the service does NOT commit. It only prepares changes in the session.
Whoever calls the service (router, script, worker) controls the transaction,
so several service calls can be combined into a single transaction.
"""

from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.models import Character, Guild
from app.modules.wow.schemas import CharacterCreate, GuildCreate

# asyncpg allows at most 32767 bound parameters per statement. A character row has 6 columns,
# so we insert in batches instead of one giant statement for a very large guild.
CHARACTER_BATCH_SIZE = 1000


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


async def upsert_characters(
    session: AsyncSession, guild_id: int | None, characters: Sequence[CharacterCreate]
) -> int:
    """Bulk upsert: store many characters with a few statements. Returns how many were stored.

    On conflict (the character already exists) we move it to `guild_id` and refresh class/spec.
    """
    # Postgres refuses an upsert that touches the same row twice in one statement
    # ("cannot affect row a second time"), so drop duplicates inside the batch first.
    unique = {(c.region, c.realm_slug, c.name): c for c in characters}
    rows = [{**c.model_dump(), "guild_id": guild_id} for c in unique.values()]

    for start in range(0, len(rows), CHARACTER_BATCH_SIZE):
        batch = rows[start : start + CHARACTER_BATCH_SIZE]
        statement = insert(Character).values(batch)
        statement = statement.on_conflict_do_update(
            index_elements=[Character.region, Character.realm_slug, Character.name],
            set_={
                # `excluded` is the row we tried to insert; Character.x is the row already there.
                "guild_id": statement.excluded.guild_id,
                # coalesce(new, old): a missing value from raider.io must not erase what we know.
                "class_name": func.coalesce(statement.excluded.class_name, Character.class_name),
                "active_spec": func.coalesce(statement.excluded.active_spec, Character.active_spec),
                "updated_at": func.now(),
            },
        )
        await session.execute(statement)
    return len(rows)


async def list_characters(
    session: AsyncSession,
    *,
    guild_id: int | None = None,
    class_name: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Character]:
    statement = select(Character)
    # Filters are optional: each one is added to the query only when it was provided.
    if guild_id is not None:
        statement = statement.where(Character.guild_id == guild_id)
    if class_name is not None:
        statement = statement.where(func.lower(Character.class_name) == class_name.lower())
    result = await session.execute(statement.order_by(Character.id).limit(limit).offset(offset))
    return list(result.scalars())
