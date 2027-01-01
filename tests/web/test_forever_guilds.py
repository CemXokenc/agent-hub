"""The Forever half of /wow/guilds and the switch between the versions."""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow import forever
from app.modules.wow.constants import FOREVER_FIRST_TIER_SLUG
from app.modules.wow.models import ForeverBoss, ForeverRaid, ForeverTier, Guild, GuildBossProgress
from app.web.constants import GUILDS_PAGE_SIZE, VERSION_COOKIE
from tests.web.helpers import (
    RAID,
    forever_entry,
    forever_progress,
    progress,
    progress_row,
    routes,
    site_for,
    site_over,
)

API = {
    "/forever/progress": forever_progress(
        forever_entry(1, "Alpha", ruleset="normal"),
        forever_entry(2, "<b>Bold</b>", region="us", pulls=7, pulls_incomplete=True),
    ),
    "/raids": [RAID],
    "/raids/progress": progress(progress_row(guild_name="Grim")),
}


async def test_the_forever_table_has_a_column_per_raid_and_marks_missing_pulls() -> None:
    async with site_for(routes(API)) as site:
        page = (await site.get("/wow/guilds?version=forever")).text

    assert ">HS</th>" in page and ">BD</th>" in page
    assert "13/13" in page and "8/9" in page
    assert "PvE" in page
    assert "7*" in page
    assert "no pull data" in page
    assert "<b>Bold</b>" not in page
    assert "https://forever.raiderio.com/guilds/eu/normal/Alpha" in page
    assert "Warcraft Logs" in page


async def test_search_keeps_the_place_and_the_version() -> None:
    async with site_for(routes(API)) as site:
        page = (await site.get("/wow/guilds?version=forever&q=bold")).text

    assert "Alpha" not in page
    assert '<td class="num">2</td>' in page
    assert "/wow/guilds?version=forever&amp;q=bold" in page


async def test_the_forever_list_has_pages() -> None:
    items = [forever_entry(i, f"Guild {i:02}") for i in range(1, GUILDS_PAGE_SIZE + 2)]
    async with site_for(routes({"/forever/progress": forever_progress(*items)})) as site:
        page = (await site.get("/wow/guilds?version=forever&page=2")).text

    assert "Guild 21" in page and "Guild 20" not in page
    assert "/wow/guilds?version=forever&amp;all=1" in page


async def test_the_switch_remembers_the_choice() -> None:
    async with site_for(routes(API)) as site:
        chosen = await site.get("/wow/guilds/version/forever")
        remembered = await site.get("/wow/guilds")
        retail_link = await site.get(f"/wow/guilds?raid={RAID['slug']}")
        back = await site.get("/wow/guilds/version/retail", follow_redirects=True)

    assert chosen.status_code == 303
    assert chosen.headers["location"] == "/wow/guilds?version=forever"
    cookie = chosen.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Secure" not in cookie
    assert "Alpha" in remembered.text
    assert "Grim" in retail_link.text
    assert "Grim" in back.text


@pytest.mark.parametrize("url", ["/wow/guilds?version=forever", "/wow/guilds?version=retail"])
async def test_only_the_switch_writes_the_cookie(url: str) -> None:
    async with site_for(routes(API)) as site:
        response = await site.get(url)

    assert "set-cookie" not in response.headers


async def test_retail_is_the_default_also_for_a_wrong_cookie() -> None:
    async with site_for(routes(API)) as site:
        site.cookies.set(VERSION_COOKIE, "classic")
        response = await site.get("/wow/guilds")

    assert "Grim" in response.text


async def test_an_unknown_version_cannot_be_chosen() -> None:
    async with site_for(routes(API)) as site:
        response = await site.get("/wow/guilds/version/classic")

    assert response.status_code in (404, 422)
    assert "set-cookie" not in response.headers


async def test_the_page_reads_the_real_api(session: AsyncSession, client: AsyncClient) -> None:
    session.add(ForeverTier(number=1, raiderio_slug=FOREVER_FIRST_TIER_SLUG))
    await session.flush()
    raid = ForeverRaid(name="Onyxia", short_name="Ony", position=1, tier=1)
    guild = Guild(game_version="forever", region="eu", realm_slug="pvp", name="ATB")
    session.add_all([raid, guild])
    await session.flush()
    boss = ForeverBoss(raid_id=raid.id, name="Onyxia")
    session.add(boss)
    await session.flush()
    await forever.save_rank(session, guild.id, FOREVER_FIRST_TIER_SLUG, 7)
    session.add(
        GuildBossProgress(guild_id=guild.id, boss_id=boss.id, killed_at=guild.created_at, pulls=3)
    )
    await session.commit()

    async with site_over(client) as site:
        page = (await site.get("/wow/guilds?version=forever")).text

    assert "ATB" in page and "1/1" in page and "Ony</th>" in page


async def test_a_full_clear_has_the_cup_before_the_name() -> None:
    body = forever_progress(
        forever_entry(1, "Done", kills=[13, 9], cleared=True), forever_entry(2, "Almost")
    )
    async with site_for(routes({"/forever/progress": body})) as site:
        page = (await site.get("/wow/guilds?version=forever")).text

    table = page.split("<tbody>")[1].split("</tbody>")[0]
    assert table.count("🏆") == 1
    assert table.index("🏆") < table.index("Done") < table.index("Almost")


async def test_the_tier_tabs_keep_the_search_and_the_chosen_tier() -> None:
    body = {**forever_progress(forever_entry(1, "Alpha")), "tier": 1, "tiers": [1, 2]}
    async with site_for(routes({"/forever/progress": body})) as site:
        page = (await site.get("/wow/guilds?version=forever&tier=1&q=al")).text
        default = (await site.get("/wow/guilds?version=forever&tier=abc")).text

    assert "/wow/guilds?version=forever&amp;tier=2&amp;q=al" in page
    assert '<input type="hidden" name="tier" value="1">' in page
    assert 'name="tier" value=' not in default
