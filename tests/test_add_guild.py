"""Adding a guild, canonical names, alias detection and game-version handling."""

import logging

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.wow.game_versions import UnsupportedGameVersionError
from app.modules.wow.models import Character, Guild
from app.modules.wow.schemas import GuildCreate
from app.modules.wow.service import track_guilds
from app.modules.wow.sync import sync_guild, sync_known_guild, sync_tracked_guilds


def raider_io(canonical_name: str) -> tuple[httpx.AsyncClient, list[str]]:
    """A fake raider.io that always answers with `canonical_name`, whatever was asked."""
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.params["name"])
        member = {"character": {"name": "Alice", "realm": "Hellscream", "class": "Mage"}}
        return httpx.Response(200, json={"name": canonical_name, "members": [member]})

    client = httpx.AsyncClient(
        base_url="https://raider.io/api/v1", transport=httpx.MockTransport(handler)
    )
    return client, requested


# --------------------------------------------------------------------- add guild


async def test_add_guild_stores_the_canonical_name_and_tracks_it(session: AsyncSession) -> None:
    client, _ = raider_io("Grim")

    async with client:
        result = await sync_guild(
            session, client, region="eu", realm="Hellscream", name="grim", track=True
        )
    await session.commit()

    assert result.guild.name == "Grim"  # typed "grim", stored as raider.io spells it
    assert result.guild.is_tracked is True
    assert result.guild.last_synced_at is not None
    assert result.characters_saved == 1


async def test_sync_guild_does_not_track_by_default(session: AsyncSession) -> None:
    client, _ = raider_io("Grim")

    async with client:
        result = await sync_guild(session, client, region="eu", realm="hellscream", name="Grim")

    assert result.guild.is_tracked is False


async def test_adding_the_same_guild_twice_never_duplicates(session: AsyncSession) -> None:
    for typed in ["Grim", "grim", "GRIM"]:
        client, _ = raider_io("Grim")
        async with client:
            await sync_guild(
                session, client, region="eu", realm="hellscream", name=typed, track=True
            )
        await session.commit()

    assert await session.scalar(select(func.count()).select_from(Guild)) == 1
    assert await session.scalar(select(func.count()).select_from(Character)) == 1


async def test_add_guild_rejects_an_unsupported_game_version(session: AsyncSession) -> None:
    client, requested = raider_io("Grim")

    async with client:
        with pytest.raises(UnsupportedGameVersionError):
            await sync_guild(
                session, client, region="eu", realm="x", name="Grim", game_version="forever"
            )

    assert requested == []  # rejected before any request was made


# ------------------------------------------------------------ canonical / alias


async def test_known_guild_adopts_canonical_capitalization(session: AsyncSession) -> None:
    await track_guilds(session, [GuildCreate(region="eu", realm_slug="hellscream", name="grim")])
    guild = (await session.execute(select(Guild))).scalar_one()
    client, _ = raider_io("Grim")

    async with client:
        await sync_known_guild(session, client, guild)

    assert guild.name == "Grim"


async def test_known_guild_warns_when_raider_io_resolves_a_different_name(
    session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    await track_guilds(session, [GuildCreate(region="eu", realm_slug="x", name="Arey")])
    guild = (await session.execute(select(Guild))).scalar_one()
    client, _ = raider_io("Ukrainian Alliance")  # the "alias" case

    with caplog.at_level(logging.WARNING):
        async with client:
            await sync_known_guild(session, client, guild)

    assert guild.name == "Arey"  # we do not silently rename on a real difference
    assert "possible duplicate or alias" in caplog.text
    assert "Ukrainian Alliance" in caplog.text


# ----------------------------------------------------------------- game versions


async def test_bulk_sync_skips_guilds_of_unsupported_versions(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory.begin() as session:
        await track_guilds(session, [GuildCreate(region="eu", realm_slug="x", name="Retail")])
        session.add(
            Guild(
                game_version="forever", region="eu", realm_slug="x", name="Other", is_tracked=True
            )
        )
    client, requested = raider_io("Retail")

    async with client:
        run = await sync_tracked_guilds(session_factory, client)

    assert requested == ["Retail"]  # the other version is stored and tracked, but not synced
    assert run.guilds_total == 1
    assert run.status == "success"
