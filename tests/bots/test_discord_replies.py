"""Discord bot replies: a faked API for edge cases, the real app for the contract."""

from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.bots.discord_bot.api import PAGE_SIZE, ApiClient, ApiError
from app.bots.discord_bot.replies import (
    HELP_TEXT,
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

    reply = await guilds_reply(fake_api(httpx.MockTransport(handler)))

    assert offsets == [0, PAGE_SIZE]
    assert len(reply.pages) == 11
    assert "Guild 0200" in reply.pages[-1]


async def test_names_cannot_inject_markdown() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=[guild(1, "**a**_b_")]))

    reply = await guilds_reply(fake_api(transport))

    assert r"\*\*a\*\*\_b\_" in reply.pages[0]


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
    long_lines = paginate(["x" * 1000] * 10, header="Season")
    short_lines = paginate(["x"] * (MAX_LINES + 1))

    assert all(len(page) <= MAX_DESCRIPTION for page in long_lines)
    assert all(page.startswith("Season\n") for page in long_lines)
    assert "".join(long_lines).count("x") == 10_000
    assert [len(page.splitlines()) for page in short_lines] == [MAX_LINES, 1]
    assert len(HELP_TEXT) <= MAX_DESCRIPTION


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
                renamed_to_name=renamed,
            )
            for expansion, boss, name, rank, renamed in [
                ("Dragonflight", "Raszageth", "Old", 10, None),
                ("Midnight", "Midnight Falls", "Old", 200, "New"),
                ("Midnight", "Midnight Falls", "First", 100, None),
            ]
        ],
    )
    await session.commit()
    api = ApiClient(client)

    guilds = await guilds_reply(api)
    results = await uwf_reply(api)
    older = await uwf_reply(api, expansion=" dragonflight ")
    champions = await uwf_reply(api, view="champions")
    stats = await uwf_reply(api, view="stats")
    nothing = await uwf_reply(api, season=9)

    assert guilds.pages[0].index("alpha") < guilds.pages[0].index("Zeta")
    newest, oldest = results.pages
    assert newest.startswith("**Midnight · Season 1** - Midnight Falls")
    assert newest.index("First") < newest.index("Old")
    assert "200 rank → New" in newest
    assert older.pages == (oldest,)
    assert champions.pages[0].splitlines() == [
        "1. **First** - wins: 1",
        "2. **Old** - wins: 1",
    ]
    assert stats.pages[0].startswith("1. **Old** - entries: 2, best place: 1")
    assert nothing.pages == ("Nothing found.",)
