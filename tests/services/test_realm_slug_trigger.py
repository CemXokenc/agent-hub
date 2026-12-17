from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.models import Guild


async def test_database_drops_apostrophes_even_without_the_schemas(session: AsyncSession) -> None:
    guild = Guild(game_version="retail", region="eu", realm_slug="Quel'Thalas", name="Grim")
    session.add(guild)
    await session.flush()
    await session.refresh(guild)

    assert guild.realm_slug == "quelthalas"
