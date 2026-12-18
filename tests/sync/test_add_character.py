"""Adding a single character (with or without a guild) through the add_character use case."""

from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.raider_io import CharacterNotFoundError, CharacterPrivateError
from app.modules.wow.game_versions import UnsupportedGameVersionError
from app.modules.wow.models import Character
from app.modules.wow.regions import UnsupportedRegionError
from app.modules.wow.schemas import CharacterCreate, GuildCreate
from app.modules.wow.service import upsert_characters, upsert_guild
from app.modules.wow.sync import add_character


def raider_io(profile: dict[str, Any] | int) -> tuple[httpx.AsyncClient, list[httpx.Request]]:
    """A fake raider.io answering every character request with `profile` (or a status code)."""
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if isinstance(profile, int):
            return httpx.Response(profile)
        return httpx.Response(200, json=profile)

    client = httpx.AsyncClient(
        base_url="https://raider.io/api/v1", transport=httpx.MockTransport(handler)
    )
    return client, requests


MDSL: dict[str, Any] = {
    "name": "Mdsl",
    "realm": "Tarren Mill",
    "class": "Demon Hunter",
    "active_spec_name": "Havoc",
    "guild": None,
}


async def count(session: AsyncSession) -> int:
    return await session.scalar(select(func.count()).select_from(Character)) or 0


async def test_adds_a_guildless_character(session: AsyncSession) -> None:
    client, _ = raider_io(MDSL)

    async with client:
        result = await add_character(session, client, region="eu", realm="tarren mill", name="mdsl")
    await session.commit()

    assert result.created is True
    assert result.guild is None
    assert result.guild_name is None
    stored = result.character
    # identity and spelling come from raider.io, not from what was typed
    assert (stored.name, stored.realm_slug, stored.guild_id) == ("Mdsl", "tarren-mill", None)
    assert (stored.class_name, stored.active_spec) == ("Demon Hunter", "Havoc")


async def test_links_the_character_to_a_guild_we_know(session: AsyncSession) -> None:
    home = await upsert_guild(
        session, GuildCreate(region="eu", realm_slug="hellscream", name="Grim")
    )
    client, _ = raider_io({**MDSL, "guild": {"name": "GRIM", "realm": "Hellscream"}})

    async with client:
        result = await add_character(session, client, region="eu", realm="tarren-mill", name="Mdsl")

    assert result.guild is not None
    assert result.guild.id == home.id  # matched ignoring case
    assert result.character.guild_id == home.id


async def test_a_guild_we_do_not_store_leaves_the_character_unlinked(session: AsyncSession) -> None:
    client, _ = raider_io({**MDSL, "guild": {"name": "Strangers", "realm": "Kazzak"}})

    async with client:
        result = await add_character(session, client, region="eu", realm="tarren-mill", name="Mdsl")

    assert result.character.guild_id is None
    assert result.guild is None
    assert result.guild_name == "Strangers"  # still reported, so the caller can tell the user


async def test_an_existing_character_is_updated_not_duplicated(session: AsyncSession) -> None:
    old_guild = await upsert_guild(session, GuildCreate(region="eu", realm_slug="x", name="Old"))
    await upsert_characters(
        session,
        old_guild.id,
        [CharacterCreate(region="eu", realm_slug="tarren-mill", name="mdsl", class_name="Mage")],
    )
    await session.commit()
    client, _ = raider_io(MDSL)  # raider.io now says: no guild, Demon Hunter

    async with client:
        result = await add_character(session, client, region="eu", realm="Tarren Mill", name="MDSL")
    await session.commit()

    assert result.created is False
    assert await count(session) == 1  # never a second row
    assert result.character.name == "Mdsl"  # canonical spelling adopted
    assert result.character.guild_id is None  # left the old guild: the link is dropped...
    assert result.character.class_name == "Demon Hunter"  # ...but the character is kept


async def test_character_not_found_stores_nothing(session: AsyncSession) -> None:
    client, _ = raider_io(404)

    async with client:
        with pytest.raises(CharacterNotFoundError):
            await add_character(session, client, region="eu", realm="x", name="Nobody")

    assert await count(session) == 0


async def test_a_private_profile_stores_nothing(session: AsyncSession) -> None:
    body = {"statusCode": 403, "error": "Forbidden", "message": "Profile is private"}
    client = httpx.AsyncClient(
        base_url="https://raider.io/api/v1",
        transport=httpx.MockTransport(lambda _: httpx.Response(403, json=body)),
    )

    async with client:
        with pytest.raises(CharacterPrivateError):
            await add_character(session, client, region="eu", realm="x", name="Hidden")

    assert await count(session) == 0


async def test_unsupported_game_version_makes_no_request(session: AsyncSession) -> None:
    client, requests = raider_io(MDSL)

    async with client:
        with pytest.raises(UnsupportedGameVersionError):
            await add_character(
                session, client, region="eu", realm="x", name="Mdsl", game_version="forever"
            )

    assert requests == []


async def test_region_typed_in_any_case_finds_the_same_character(session: AsyncSession) -> None:
    home = await upsert_guild(
        session, GuildCreate(region="eu", realm_slug="hellscream", name="Grim")
    )
    client, _ = raider_io({**MDSL, "guild": {"name": "Grim", "realm": "Hellscream"}})

    async with client:
        await add_character(session, client, region="eu", realm="tarren-mill", name="Mdsl")
        again = await add_character(
            session, client, region=" EU ", realm="tarren-mill", name="Mdsl"
        )

    assert again.created is False
    assert again.character.guild_id == home.id
    assert await count(session) == 1


async def test_an_unsupported_region_is_rejected_before_any_request(session: AsyncSession) -> None:
    client, requests = raider_io(MDSL)

    async with client:
        with pytest.raises(UnsupportedRegionError):
            await add_character(session, client, region="kr", realm="x", name="Mdsl")

    assert requests == []


async def test_apostrophes_are_dropped_from_the_request_and_the_stored_realm(
    session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    client, requests = raider_io({**MDSL, "realm": "Quel'Thalas"})

    async with client:
        result = await add_character(session, client, region="eu", realm="Quel'Thalas", name="Mdsl")

    assert requests[0].url.params["realm"] == "quelthalas"
    assert result.character.realm_slug == "quelthalas"
    assert "add it to REALM_NAMES" not in caplog.text  # it is already listed
