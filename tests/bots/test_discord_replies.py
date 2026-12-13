"""Discord bot replies: a faked API for edge cases, the real app for the contract."""

from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.bots.discord_bot.api import PAGE_SIZE, ApiClient, ApiError
from app.bots.discord_bot.replies import (
    MAX_DESCRIPTION,
    MAX_LINES,
    guilds_reply,
    paginate,
    uwf_reply,
)
from app.modules.wow.schemas import GuildCreate, UwfKillCreate
from app.modules.wow.service import track_guilds
from app.modules.wow.uwf import import_kills


def guild(number: int, name: str) -> dict[str, Any]:
    return {
        "id": number,
        "game_version": "retail",
        "region": "eu",
        "realm_slug": "tarren-mill",
        "name": name,
        "is_tracked": True,
        "last_synced_at": None,
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-01T00:00:00Z",
    }


def fake_api(handler: httpx.MockTransport) -> ApiClient:
    return ApiClient(httpx.AsyncClient(transport=handler, base_url="http://api"))


async def test_all_api_pages_of_guilds_are_read() -> None:
    rows = [guild(i, f"Guild {i:04}") for i in range(PAGE_SIZE + 1)]
    offsets: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        offset = int(request.url.params["offset"])
        offsets.append(offset)
        return httpx.Response(200, json=rows[offset : offset + PAGE_SIZE])

    reply = await guilds_reply(fake_api(httpx.MockTransport(handler)), page=999)

    assert offsets == [0, PAGE_SIZE]
    assert reply.footer == f"Сторінка 11/11 · усього: {PAGE_SIZE + 1}"
    assert "Guild 0200" in reply.description


async def test_names_cannot_inject_markdown() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=[guild(1, "**a**_b_")]))

    reply = await guilds_reply(fake_api(transport))

    assert r"\*\*a\*\*\_b\_" in reply.description


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500),
        httpx.Response(200, text="<html>"),
        httpx.Response(200, json={"detail": "not a list"}),
    ],
)
async def test_a_bad_answer_is_an_api_error(response: httpx.Response) -> None:
    api = fake_api(httpx.MockTransport(lambda _: response))

    with pytest.raises(ApiError):
        await guilds_reply(api)
    with pytest.raises(ApiError):
        await uwf_reply(api)


async def test_an_unreachable_api_is_an_api_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(ApiError):
        await guilds_reply(fake_api(httpx.MockTransport(handler)))


def test_pages_respect_both_discord_limits() -> None:
    long_lines = paginate(["x" * 1000] * 10)
    short_lines = paginate(["x"] * (MAX_LINES + 1))

    assert all(len(page) <= MAX_DESCRIPTION for page in long_lines)
    assert "".join(long_lines).count("x") == 10_000
    assert [len(page.splitlines()) for page in short_lines] == [MAX_LINES, 1]


async def test_replies_work_with_the_real_api(client: AsyncClient, session: AsyncSession) -> None:
    await track_guilds(
        session,
        [
            GuildCreate(region="eu", realm_slug="hellscream", name="Zeta"),
            GuildCreate(region="eu", realm_slug="Tarren Mill", name="alpha"),
        ],
    )
    await import_kills(
        session,
        [
            UwfKillCreate(
                expansion=expansion,
                season=1,
                boss=boss,
                realm="hellscream",
                guild_name=name,
                world_rank=rank,
            )
            for expansion, boss, name, rank in [
                ("Dragonflight", "Raszageth", "Old", 10),
                ("Midnight", "Midnight Falls", "Second", 200),
                ("Midnight", "Midnight Falls", "First", 100),
            ]
        ],
    )
    await session.commit()
    api = ApiClient(client)

    guilds = await guilds_reply(api)
    latest = await uwf_reply(api)
    older = await uwf_reply(api, expansion=" dragonflight ")
    nothing = await uwf_reply(api, season=9)

    assert guilds.description.index("alpha") < guilds.description.index("Zeta")
    assert latest.title == "UWF · Midnight, сезон 1: Midnight Falls"
    assert latest.description.index("First") < latest.description.index("Second")
    assert "Old" not in latest.description
    assert "Old" in older.description
    assert nothing.description == "Нічого не знайдено."
