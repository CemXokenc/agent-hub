"""Business logic of the WoW module.

Rule: the service does NOT commit. It only prepares changes in the session.
Whoever calls the service (router, script, worker) controls the transaction,
so several service calls can be combined into a single transaction.
"""

from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.models import Character, Guild, SyncRun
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


async def track_guilds(session: AsyncSession, guilds: Sequence[GuildCreate]) -> int:
    """Create the given guilds (if missing) and mark all of them as tracked. Returns the count.

    One statement is enough here: 4 columns per guild stays far below asyncpg's limit of
    32767 bound parameters even for thousands of guilds.
    """
    unique = {(g.region, g.realm_slug, g.name): g for g in guilds}
    if not unique:
        return 0
    rows = [{**g.model_dump(), "is_tracked": True} for g in unique.values()]
    statement = (
        insert(Guild)
        .values(rows)
        .on_conflict_do_update(
            index_elements=[Guild.region, Guild.realm_slug, Guild.name],
            set_={"is_tracked": True, "updated_at": func.now()},
        )
    )
    await session.execute(statement)
    return len(rows)


async def list_guilds(
    session: AsyncSession,
    *,
    tracked: bool | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Guild]:
    statement = select(Guild)
    if tracked is not None:  # optional filter: None means "do not filter"
        statement = statement.where(Guild.is_tracked == tracked)
    result = await session.execute(statement.order_by(Guild.id).limit(limit).offset(offset))
    return list(result.scalars())


async def list_tracked_guilds(session: AsyncSession) -> list[Guild]:
    """All tracked guilds, no pagination: the sync has to visit every one of them."""
    result = await session.execute(
        select(Guild).where(Guild.is_tracked.is_(True)).order_by(Guild.id)
    )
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


async def list_sync_runs(session: AsyncSession, *, limit: int = 20) -> list[SyncRun]:
    """Newest runs first. `id` breaks ties between runs that started at the same instant."""
    result = await session.execute(
        select(SyncRun).order_by(SyncRun.started_at.desc(), SyncRun.id.desc()).limit(limit)
    )
    return list(result.scalars())
