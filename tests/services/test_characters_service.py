import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.models import Character, Guild
from app.modules.wow.schemas import CharacterCreate, GuildCreate
from app.modules.wow.service import (
    list_characters,
    list_characters_to_sync,
    upsert_characters,
    upsert_guild,
)


def character(name: str, **extra: str | None) -> CharacterCreate:
    return CharacterCreate(region="eu", realm_slug="hellscream", name=name, **extra)


async def make_guild(session: AsyncSession, name: str = "Grim") -> Guild:
    return await upsert_guild(session, GuildCreate(region="eu", realm_slug="hellscream", name=name))


async def count_characters(session: AsyncSession) -> int:
    return await session.scalar(select(func.count()).select_from(Character)) or 0


async def test_upsert_characters_is_idempotent(session: AsyncSession) -> None:
    guild = await make_guild(session)
    batch = [character("Alice"), character("Bob")]

    assert await upsert_characters(session, guild.id, batch) == 2
    assert await upsert_characters(session, guild.id, batch) == 2
    await session.commit()

    assert await count_characters(session) == 2  # no duplicates


async def test_upsert_characters_empty_list(session: AsyncSession) -> None:
    guild = await make_guild(session)

    assert await upsert_characters(session, guild.id, []) == 0


async def test_upsert_characters_drops_duplicates_inside_batch(
    session: AsyncSession,
) -> None:
    guild = await make_guild(session)

    # Without de-duplication Postgres would raise "cannot affect row a second time".
    saved = await upsert_characters(session, guild.id, [character("Alice"), character("Alice")])
    await session.commit()

    assert saved == 1
    assert await count_characters(session) == 1


async def test_character_moves_to_another_guild(session: AsyncSession) -> None:
    old_guild = await make_guild(session, "Old")
    new_guild = await make_guild(session, "New")
    await upsert_characters(session, old_guild.id, [character("Alice")])

    await upsert_characters(session, new_guild.id, [character("Alice")])
    await session.commit()

    guild_id = await session.scalar(select(Character.guild_id).where(Character.name == "Alice"))
    assert guild_id == new_guild.id


async def test_missing_values_do_not_erase_known_ones(session: AsyncSession) -> None:
    guild = await make_guild(session)
    await upsert_characters(
        session, guild.id, [character("Alice", class_name="Mage", active_spec="Frost")]
    )

    await upsert_characters(session, guild.id, [character("Alice")])  # no class, no spec
    await session.commit()

    row = (
        await session.execute(
            select(Character.class_name, Character.active_spec).where(Character.name == "Alice")
        )
    ).one()
    assert tuple(row) == ("Mage", "Frost")


async def test_deleting_guild_keeps_characters(session: AsyncSession) -> None:
    guild = await make_guild(session)
    await upsert_characters(session, guild.id, [character("Alice")])
    await session.commit()

    await session.execute(delete(Guild).where(Guild.id == guild.id))
    await session.commit()

    # ondelete="SET NULL": the character survives and just loses its guild.
    result = await session.execute(select(Character.guild_id).where(Character.name == "Alice"))
    assert result.scalar_one() is None


async def test_list_characters_filters(session: AsyncSession) -> None:
    grim = await make_guild(session, "Grim")
    other = await make_guild(session, "Other")
    await upsert_characters(
        session,
        grim.id,
        [character("Alice", class_name="Mage"), character("Bob", class_name="Priest")],
    )
    await upsert_characters(session, other.id, [character("Carol", class_name="Mage")])
    await session.commit()

    in_grim = await list_characters(session, guild_id=grim.id)
    mages = await list_characters(session, class_name="mage")  # case-insensitive
    grim_mages = await list_characters(session, guild_id=grim.id, class_name="Mage")

    assert {c.name for c in in_grim} == {"Alice", "Bob"}
    assert {c.name for c in mages} == {"Alice", "Carol"}
    assert [c.name for c in grim_mages] == ["Alice"]


async def test_renamed_characters_are_stored_but_not_listed(session: AsyncSession) -> None:
    await upsert_characters(session, None, [character("Newname"), character("Oldname-218704530")])

    listed = await list_characters(session)

    assert [c.name for c in listed] == ["Newname"]
    assert await count_characters(session) == 2


@pytest.mark.parametrize("per_guild", [None, 1])
async def test_renamed_characters_are_not_queued(
    session: AsyncSession, per_guild: int | None
) -> None:
    guild = await make_guild(session)
    # The renamed one is first, so it must not take the only place of the guild either.
    await upsert_characters(session, guild.id, [character("Oldname-218704530")])
    await upsert_characters(session, guild.id, [character("Newname")])

    queued = await list_characters_to_sync(
        session, game_versions=["retail"], limit=None, per_guild=per_guild
    )

    assert [c.name for c in queued] == ["Newname"]
