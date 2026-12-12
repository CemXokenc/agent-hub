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
