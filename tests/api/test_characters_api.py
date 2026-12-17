from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.schemas import CharacterCreate, GuildCreate
from app.modules.wow.service import upsert_characters, upsert_guild


async def seed(session: AsyncSession) -> int:
    """Two guilds, three characters. Returns the id of the first guild."""
    grim = await upsert_guild(
        session, GuildCreate(region="eu", realm_slug="hellscream", name="Grim")
    )
    other = await upsert_guild(
        session, GuildCreate(region="eu", realm_slug="hellscream", name="Other")
    )
    await upsert_characters(
        session,
        grim.id,
        [
            CharacterCreate(region="eu", realm_slug="hellscream", name="Alice", class_name="Mage"),
            CharacterCreate(region="eu", realm_slug="hellscream", name="Bob", class_name="Priest"),
        ],
    )
    await upsert_characters(
        session,
        other.id,
        [CharacterCreate(region="eu", realm_slug="hellscream", name="Carol", class_name="Mage")],
    )
    await session.commit()
    return grim.id


async def test_list_guild_characters(client: AsyncClient, session: AsyncSession) -> None:
    guild_id = await seed(session)

    response = await client.get(f"/guilds/{guild_id}/characters")

    assert response.status_code == 200
    assert {c["name"] for c in response.json()} == {"Alice", "Bob"}


async def test_list_guild_characters_unknown_guild(client: AsyncClient) -> None:
    response = await client.get("/guilds/999/characters")

    assert response.status_code == 404


async def test_list_guild_characters_empty_guild(
    client: AsyncClient, session: AsyncSession
) -> None:
    guild = await upsert_guild(session, GuildCreate(region="eu", realm_slug="x", name="Empty"))
    await session.commit()

    response = await client.get(f"/guilds/{guild.id}/characters")

    assert response.status_code == 200  # the guild exists, it simply has no members
    assert response.json() == []


async def test_list_characters_filters(client: AsyncClient, session: AsyncSession) -> None:
    guild_id = await seed(session)

    all_characters = await client.get("/characters")
    mages = await client.get("/characters", params={"class_name": "mage"})
    grim_mages = await client.get(
        "/characters", params={"guild_id": guild_id, "class_name": "Mage"}
    )

    assert len(all_characters.json()) == 3
    assert {c["name"] for c in mages.json()} == {"Alice", "Carol"}
    assert [c["name"] for c in grim_mages.json()] == ["Alice"]


async def test_character_response_shape(client: AsyncClient, session: AsyncSession) -> None:
    await seed(session)

    [alice] = (await client.get("/characters", params={"class_name": "Mage", "limit": 1})).json()

    assert alice["name"] == "Alice"
    assert alice["realm_slug"] == "hellscream"
    assert alice["guild_id"] is not None
    assert {
        "id",
        "region",
        "class_name",
        "active_spec",
        "created_at",
        "updated_at",
    } <= alice.keys()


async def test_characters_pagination_validation(client: AsyncClient) -> None:
    assert (await client.get("/characters", params={"limit": 0})).status_code == 422
    assert (await client.get("/characters", params={"limit": 201})).status_code == 422


async def test_character_has_a_realm_name_for_people(
    client: AsyncClient, session: AsyncSession
) -> None:
    await upsert_characters(
        session, None, [CharacterCreate(region="eu", realm_slug="Quel'Thalas", name="Dana")]
    )
    await session.commit()

    response = await client.get("/characters")

    assert response.status_code == 200
    [character] = response.json()
    assert (character["realm_slug"], character["realm_name"]) == ("quelthalas", "Quel'Thalas")
