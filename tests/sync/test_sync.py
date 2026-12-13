"""End-to-end test of the sync use case: fake raider.io -> real test database."""

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.models import Character, Guild
from app.modules.wow.sync import sync_guild

PAYLOAD = {
    "name": "Grim",
    "members": [
        {
            "character": {
                "name": "Alice",
                "realm": "Tarren Mill",
                "class": "Mage",
                "active_spec_name": "Frost",
            }
        },
        {"character": {"name": "Bob", "realm": "Hellscream", "class": "Priest"}},
    ],
}


def fake_raider_io() -> httpx.AsyncClient:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=PAYLOAD))
    return httpx.AsyncClient(base_url="https://raider.io/api/v1", transport=transport)


async def test_sync_guild_saves_guild_and_members(session: AsyncSession) -> None:
    async with fake_raider_io() as client:
        result = await sync_guild(session, client, region="eu", realm="hellscream", name="grim")
    await session.commit()

    assert result.characters_saved == 2
    assert result.guild.name == "Grim"  # canonical name from raider.io, not what we typed
    rows = (
        await session.execute(
            select(Character.name, Character.realm_slug, Character.guild_id).order_by(
                Character.name
            )
        )
    ).all()
    assert [tuple(row) for row in rows] == [
        (
            "Alice",
            "tarren-mill",
            result.guild.id,
        ),  # realm name was normalized to a slug
        ("Bob", "hellscream", result.guild.id),
    ]


async def test_sync_guild_twice_creates_no_duplicates(session: AsyncSession) -> None:
    for _ in range(2):
        async with fake_raider_io() as client:
            await sync_guild(session, client, region="eu", realm="hellscream", name="Grim")
        await session.commit()

    guilds = await session.scalar(select(func.count()).select_from(Guild))
    characters = await session.scalar(select(func.count()).select_from(Character))
    assert (guilds, characters) == (1, 2)
