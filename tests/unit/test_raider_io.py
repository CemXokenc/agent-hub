"""raider.io client tests WITHOUT the real network: httpx.MockTransport serves canned responses."""

import httpx
import pytest

from app.integrations.raider_io import (
    CharacterNotFoundError,
    GuildNotFoundError,
    RaiderIoError,
    fetch_character,
    fetch_guild,
)


def make_client(handler: httpx.MockTransport) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url="https://raider.io/api/v1", transport=handler)


async def test_fetch_guild_ok() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"name": "Grim", "x": 1}))

    async with make_client(transport) as client:
        guild = await fetch_guild(client, region="eu", realm="hellscream", name="Grim")

    assert guild.name == "Grim"
    assert guild.members == []  # `members` is optional in the response


async def test_fetch_guild_parses_members() -> None:
    payload = {
        "name": "Grim",
        "members": [
            {
                "rank": 0,
                "character": {
                    "name": "Alice",
                    "realm": "Tarren Mill",
                    "class": "Mage",
                    "active_spec_name": "Frost",
                    "extra": "ignored",
                },
            },
            {"rank": 3, "character": {"name": "Bob", "realm": "Hellscream"}},
        ],
    }
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=payload))

    async with make_client(transport) as client:
        guild = await fetch_guild(client, region="eu", realm="hellscream", name="Grim")

    alice, bob = (member.character for member in guild.members)
    assert (alice.name, alice.realm, alice.class_name, alice.active_spec_name) == (
        "Alice",
        "Tarren Mill",
        "Mage",
        "Frost",
    )
    assert bob.class_name is None  # missing optional fields default to None


async def test_fetch_guild_requests_members_field() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.url.params)
        return httpx.Response(200, json={"name": "Grim"})

    async with make_client(httpx.MockTransport(handler)) as client:
        await fetch_guild(client, region="eu", realm="hellscream", name="Grim")

    assert seen["fields"] == "members"


async def test_fetch_guild_not_found() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(404))

    async with make_client(transport) as client:
        with pytest.raises(GuildNotFoundError):
            await fetch_guild(client, region="eu", realm="x", name="Nope")


async def test_fetch_guild_bad_format() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"unexpected": True}))

    async with make_client(transport) as client:
        with pytest.raises(RaiderIoError):
            await fetch_guild(client, region="eu", realm="x", name="Grim")


async def test_fetch_guild_bad_request_hints_at_region_and_realm() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(400))

    async with make_client(transport) as client:
        with pytest.raises(RaiderIoError, match="check the region and realm"):
            await fetch_guild(client, region="us", realm="galakrond", name="Grim")


# ------------------------------------------------------------ character profile


async def test_fetch_character_with_a_guild() -> None:
    payload = {
        "name": "Mdsl",
        "realm": "Tarren Mill",
        "class": "Demon Hunter",
        "active_spec_name": "Havoc",
        "guild": {"name": "Grim", "realm": "Hellscream", "extra": 1},
        "profile_url": "ignored",
    }
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=payload))

    async with make_client(transport) as client:
        profile = await fetch_character(client, region="eu", realm="tarren-mill", name="mdsl")

    assert (profile.name, profile.realm, profile.class_name) == (
        "Mdsl",
        "Tarren Mill",
        "Demon Hunter",
    )
    assert profile.active_spec_name == "Havoc"
    assert profile.guild is not None
    assert (profile.guild.name, profile.guild.realm) == ("Grim", "Hellscream")


@pytest.mark.parametrize(
    "guild_part",
    [{"guild": None}, {}],  # raider.io may send an explicit null, or omit the key entirely
    ids=["explicit-null", "key-missing"],
)
async def test_fetch_character_without_a_guild(guild_part: dict[str, None]) -> None:
    payload = {"name": "Mdsl", "realm": "Tarren Mill", "class": "Mage", **guild_part}
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=payload))

    async with make_client(transport) as client:
        profile = await fetch_character(client, region="eu", realm="tarren-mill", name="Mdsl")

    assert profile.guild is None


async def test_fetch_character_asks_for_the_guild_field() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.url.params)
        seen["path"] = request.url.path
        return httpx.Response(200, json={"name": "Mdsl", "realm": "Tarren Mill"})

    async with make_client(httpx.MockTransport(handler)) as client:
        await fetch_character(client, region="eu", realm="tarren-mill", name="Mdsl")

    assert seen["fields"] == "guild,mythic_plus_scores_by_season:current"
    assert seen["path"].endswith("/characters/profile")


async def test_fetch_character_not_found() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(404))

    async with make_client(transport) as client:
        with pytest.raises(CharacterNotFoundError):
            await fetch_character(client, region="eu", realm="x", name="Nobody")


async def test_character_not_found_is_a_raider_io_error() -> None:
    # callers that only care about "raider.io failed" can catch the base class
    assert issubclass(CharacterNotFoundError, RaiderIoError)


async def test_fetch_character_bad_format() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"nope": True}))

    async with make_client(transport) as client:
        with pytest.raises(RaiderIoError):
            await fetch_character(client, region="eu", realm="x", name="Mdsl")


async def test_fetch_character_reads_season_scores() -> None:
    """The shape of a real raider.io answer (shortened)."""
    scores = {"all": 4143.3, "dps": 0, "healer": 0, "tank": 4143.3, "spec_2": 4143.3}
    payload = {
        "name": "Kodidru",
        "realm": "Tarren Mill",
        "mythic_plus_scores_by_season": [
            {"season": "season-mn-2", "scores": scores, "segments": {}}
        ],
    }
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=payload))

    async with make_client(transport) as client:
        result = await fetch_character(client, region="eu", realm="tarren-mill", name="Kodidru")

    [season] = result.mythic_plus_scores_by_season
    assert season.season == "season-mn-2"
    assert (season.scores.score_all, season.scores.score_spec_2) == (4143.3, 4143.3)
