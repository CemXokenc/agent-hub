"""Importing a hand-written character list next to characters found in guild rosters.

The rule these tests protect: an import must never duplicate a character and never change one
that is already known (above all, never wipe its guild).
"""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.models import Character
from app.modules.wow.schemas import CharacterCreate, GuildCreate
from app.modules.wow.service import ensure_characters, upsert_characters, upsert_guild


def character(name: str, *, realm: str = "tarren-mill", **extra: str | None) -> CharacterCreate:
    return CharacterCreate(region="eu", realm_slug=realm, name=name, **extra)


async def total(session: AsyncSession) -> int:
    return await session.scalar(select(func.count()).select_from(Character)) or 0


async def test_new_characters_are_added_as_guildless(session: AsyncSession) -> None:
    result = await ensure_characters(session, [character("Mdsl"), character("Kodidh")])
    await session.commit()

    assert (result.created, result.existing, result.duplicates_in_input) == (2, 0, 0)
    guild_ids = (await session.execute(select(Character.guild_id))).scalars().all()
    assert guild_ids == [None, None]


async def test_a_character_found_in_a_guild_is_not_touched(session: AsyncSession) -> None:
    """The scenario from the old addCharacters.txt: the character has since joined a guild."""
    home = await upsert_guild(session, GuildCreate(region="eu", realm_slug="x", name="Grim"))
    await upsert_characters(
        session, home.id, [character("Mdsl", class_name="Demon Hunter", active_spec="Havoc")]
    )
    await session.commit()

    result = await ensure_characters(session, [character("Mdsl"), character("Brandnew")])
    await session.commit()

    assert (result.created, result.existing) == (1, 1)
    assert await total(session) == 2  # no duplicate
    row = (
        await session.execute(
            select(Character.guild_id, Character.class_name, Character.active_spec).where(
                Character.name == "Mdsl"
            )
        )
    ).one()
    assert tuple(row) == (home.id, "Demon Hunter", "Havoc")  # guild and details intact


async def test_a_differently_spelled_duplicate_is_recognised(session: AsyncSession) -> None:
    await upsert_characters(session, None, [character("Áldaföðr")])
    await session.commit()

    result = await ensure_characters(session, [character("ÁLDAFÖÐR")])
    await session.commit()

    assert (result.created, result.existing) == (0, 1)
    assert await session.scalar(select(Character.name)) == "Áldaföðr"  # stored spelling kept


async def test_repeats_inside_the_list_are_reported(session: AsyncSession) -> None:
    result = await ensure_characters(session, [character("Mdsl"), character("MDSL")])
    await session.commit()

    assert (result.created, result.duplicates_in_input) == (1, 1)
    assert await total(session) == 1


async def test_importing_twice_changes_nothing(session: AsyncSession) -> None:
    batch = [character("Mdsl"), character("Kodidh")]
    await ensure_characters(session, batch)

    second = await ensure_characters(session, batch)
    await session.commit()

    assert (second.created, second.existing) == (0, 2)
    assert await total(session) == 2


async def test_empty_list(session: AsyncSession) -> None:
    result = await ensure_characters(session, [])

    assert (result.created, result.existing, result.duplicates_in_input) == (0, 0, 0)
