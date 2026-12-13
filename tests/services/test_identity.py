"""The identity rules: no duplicates, ever.

A guild/character is identified by game version + region + realm + name, where the name is
compared ignoring case. These tests protect the most important data rule of the project.
"""

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.models import Character, Guild
from app.modules.wow.schemas import CharacterCreate, GuildCreate
from app.modules.wow.service import track_guilds, upsert_characters, upsert_guild


def guild(name: str, *, region: str = "eu", realm: str = "hellscream") -> GuildCreate:
    return GuildCreate(region=region, realm_slug=realm, name=name)


def character(name: str, *, region: str = "eu", realm: str = "hellscream") -> CharacterCreate:
    return CharacterCreate(region=region, realm_slug=realm, name=name)


async def count(session: AsyncSession, model: type[Guild] | type[Character]) -> int:
    return await session.scalar(select(func.count()).select_from(model)) or 0


# ----------------------------------------------------------------------- guilds


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("Grim", "GRIM"),
        ("Grim", "grim"),
        ("Нехай Щастить", "НЕХАЙ ЩАСТИТЬ"),  # the rule must work for Cyrillic as well
        ("Lunaría", "LUNARÍA"),  # ...and for accented letters
    ],
)
async def test_guild_name_is_case_insensitive(
    session: AsyncSession, first: str, second: str
) -> None:
    one = await upsert_guild(session, guild(first))
    two = await upsert_guild(session, guild(second))
    await session.commit()

    assert one.id == two.id
    assert await count(session, Guild) == 1


async def test_upsert_guild_adopts_the_latest_spelling(session: AsyncSession) -> None:
    await upsert_guild(session, guild("grim"))

    updated = await upsert_guild(session, guild("Grim"))  # e.g. the canonical spelling
    await session.commit()

    assert updated.name == "Grim"


async def test_track_guilds_keeps_the_stored_spelling(session: AsyncSession) -> None:
    await upsert_guild(session, guild("Grim"))  # canonical, as returned by raider.io

    await track_guilds(session, [guild("grim")])  # typed by a human in a list
    await session.commit()

    stored = (await session.execute(select(Guild))).scalar_one()
    assert (stored.name, stored.is_tracked) == ("Grim", True)


async def test_same_name_in_another_region_or_realm_is_a_different_guild(
    session: AsyncSession,
) -> None:
    await upsert_guild(session, guild("Grim"))
    await upsert_guild(session, guild("Grim", region="us"))
    await upsert_guild(session, guild("Grim", realm="tarren-mill"))
    await session.commit()

    assert await count(session, Guild) == 3


async def test_database_rejects_a_duplicate_guild_even_without_our_code(
    session: AsyncSession,
) -> None:
    session.add(Guild(region="eu", realm_slug="x", name="Grim"))
    await session.commit()

    session.add(Guild(region="eu", realm_slug="x", name="GRIM"))  # bypasses the service
    with pytest.raises(IntegrityError):
        await session.commit()


async def test_game_version_is_part_of_the_guild_identity(session: AsyncSession) -> None:
    session.add(Guild(game_version="retail", region="eu", realm_slug="x", name="Grim"))
    session.add(Guild(game_version="forever", region="eu", realm_slug="x", name="Grim"))

    await session.commit()  # no conflict: different game versions

    assert await count(session, Guild) == 2


# ------------------------------------------------------------------- characters


@pytest.mark.parametrize(
    ("first", "second"),
    [("Alice", "ALICE"), ("Аліса", "АЛІСА"), ("Zoë", "ZOË")],
)
async def test_character_name_is_case_insensitive(
    session: AsyncSession, first: str, second: str
) -> None:
    await upsert_characters(session, None, [character(first)])
    await upsert_characters(session, None, [character(second)])
    await session.commit()

    assert await count(session, Character) == 1


async def test_case_variants_inside_one_batch_are_one_character(session: AsyncSession) -> None:
    saved = await upsert_characters(session, None, [character("Alice"), character("ALICE")])
    await session.commit()

    assert saved == 1
    assert await count(session, Character) == 1


async def test_character_adopts_the_latest_spelling(session: AsyncSession) -> None:
    await upsert_characters(session, None, [character("alice")])
    await upsert_characters(session, None, [character("Alice")])
    await session.commit()

    assert await session.scalar(select(Character.name)) == "Alice"


async def test_same_name_on_another_realm_or_region_is_a_different_character(
    session: AsyncSession,
) -> None:
    await upsert_characters(
        session,
        None,
        [
            character("Alice"),
            character("Alice", realm="tarren-mill"),
            character("Alice", region="us"),
        ],
    )
    await session.commit()

    assert await count(session, Character) == 3


async def test_character_without_a_guild_can_join_a_guild_later(session: AsyncSession) -> None:
    """The 'guildless character who later joins a guild' scenario: one row, updated in place."""
    await upsert_characters(session, None, [character("Alice")])  # added manually, guildless
    home = await upsert_guild(session, guild("Grim"))

    await upsert_characters(session, home.id, [character("Alice")])  # now seen in a guild roster
    await session.commit()

    assert await count(session, Character) == 1
    assert await session.scalar(select(Character.guild_id)) == home.id


async def test_character_who_leaves_stays_in_the_database(session: AsyncSession) -> None:
    home = await upsert_guild(session, guild("Grim"))
    await upsert_characters(session, home.id, [character("Alice")])
    await session.commit()

    await upsert_characters(session, None, [character("Alice")])  # now guildless
    await session.commit()

    assert await count(session, Character) == 1  # never deleted
    assert await session.scalar(select(Character.guild_id)) is None


async def test_database_rejects_a_duplicate_character_even_without_our_code(
    session: AsyncSession,
) -> None:
    session.add(Character(region="eu", realm_slug="x", name="Alice"))
    await session.commit()

    session.add(Character(region="eu", realm_slug="x", name="ALICE"))
    with pytest.raises(IntegrityError):
        await session.commit()
