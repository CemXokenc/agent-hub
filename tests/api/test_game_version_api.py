from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.models import Character, Guild


async def test_guilds_expose_and_filter_by_game_version(
    client: AsyncClient, session: AsyncSession
) -> None:
    session.add(Guild(game_version="retail", region="eu", realm_slug="x", name="Retail Guild"))
    session.add(Guild(game_version="forever", region="eu", realm_slug="x", name="Other Guild"))
    await session.commit()

    everything = (await client.get("/guilds")).json()
    retail = (await client.get("/guilds", params={"game_version": "retail"})).json()
    nothing = (await client.get("/guilds", params={"game_version": "missing"})).json()

    assert {g["game_version"] for g in everything} == {"retail", "forever"}
    assert [g["name"] for g in retail] == ["Retail Guild"]
    assert nothing == []


async def test_characters_expose_and_filter_by_game_version(
    client: AsyncClient, session: AsyncSession
) -> None:
    session.add(Character(game_version="retail", region="eu", realm_slug="x", name="Alice"))
    session.add(Character(game_version="forever", region="eu", realm_slug="x", name="Bob"))
    await session.commit()

    retail = (await client.get("/characters", params={"game_version": "retail"})).json()

    assert [c["name"] for c in retail] == ["Alice"]
    assert retail[0]["game_version"] == "retail"
