"""raider.io client tests WITHOUT the real network: httpx.MockTransport serves canned responses."""

import httpx
import pytest

from app.integrations.raider_io import GuildNotFoundError, RaiderIoError, fetch_guild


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
