from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.schemas import GuildCreate
from app.modules.wow.service import upsert_guild


async def test_list_guilds_empty(client: AsyncClient) -> None:
    response = await client.get("/guilds")

    assert response.status_code == 200
    assert response.json() == []


async def test_list_guilds_returns_saved_guild(client: AsyncClient, session: AsyncSession) -> None:
    await upsert_guild(session, GuildCreate(region="eu", realm_slug="Tarren Mill", name="Test"))
    await session.commit()

    response = await client.get("/guilds")

    assert response.status_code == 200
    [guild] = response.json()  # exactly one item, otherwise unpacking fails
    assert guild["name"] == "Test"
    assert guild["realm_slug"] == "tarren-mill"  # the schema normalizes the realm


async def test_get_guild_not_found(client: AsyncClient) -> None:
    response = await client.get("/guilds/999")

    assert response.status_code == 404


async def test_pagination_limit(client: AsyncClient, session: AsyncSession) -> None:
    for number in range(3):
        await upsert_guild(session, GuildCreate(region="eu", realm_slug="x", name=f"G{number}"))
    await session.commit()

    response = await client.get("/guilds", params={"limit": 2})

    assert len(response.json()) == 2
