"""The pages of the website, over a faked API (edge cases) and over the real one (the contract)."""

import html

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.schemas import UwfKillCreate
from app.modules.wow.uwf import import_kills
from tests.ranking_data import add_guild, add_player, set_cutoff
from tests.web.helpers import (
    OLD_RAID,
    RAID,
    kill,
    progress,
    progress_row,
    ranked,
    routes,
    site_for,
    site_over,
)


async def test_the_home_page_links_to_every_page_and_the_site_is_healthy() -> None:
    async with site_for(routes({})) as site:
        home = await site.get("/")
        health = await site.get("/health")

    assert home.status_code == 200
    for path in ("/wow/guilds", "/wow/rank", "/wow/tournament", "/wow/uwf"):
        assert f'href="{path}"' in home.text
    assert health.json() == {"status": "ok"}


async def test_every_answer_has_the_security_headers_and_htmx_is_served() -> None:
    async with site_for(routes({})) as site:
        home = await site.get("/")
        script = await site.get("/static/htmx.min.js")

    assert home.headers["X-Content-Type-Options"] == "nosniff"
    assert home.headers["X-Frame-Options"] == "DENY"
    assert script.status_code == 200
    assert script.content.startswith(b"var htmx=")


async def test_an_unknown_page_is_a_404_page() -> None:
    async with site_for(routes({})) as site:
        response = await site.get("/nope")

    assert response.status_code == 404
    assert "There is no such page." in response.text


async def test_guilds_show_progress_and_escape_names() -> None:
    body = progress(
        progress_row(guild_name="<script>alert(1)</script>"),
        progress_row(
            guild_name="Done", difficulty="mythic", bosses_killed=9, world_rank=None, pulls=None,
            best_percent=None,
        ),
    )  # fmt: skip
    table = {"/raids": [OLD_RAID, RAID], "/raids/progress": body}
    async with site_for(routes(table)) as site:
        response = await site.get("/wow/guilds")

    page = response.text
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    assert "3/9 H" in page
    assert "12.5%" in page
    assert "9/9 M 🏆" in page
    assert page.index("The Raid") < page.index("The Old Raid")  # the newest raid first
    assert "Updated" in page


async def test_guild_search_keeps_the_place_in_the_whole_ranking() -> None:
    body = progress(
        progress_row(guild_name="Alpha"),
        progress_row(guild_name="Bravo"),
        progress_row(guild_name="Charlie"),
    )
    table = {"/raids": [RAID], "/raids/progress": body}
    async with site_for(routes(table)) as site:
        found = await site.get("/wow/guilds", params={"q": "  CHAR "})
        nothing = await site.get("/wow/guilds", params={"q": "zzz"})

    assert "<strong>Charlie</strong>" in found.text
    assert "Alpha" not in found.text
    assert '<td class="num">3</td>' in found.text
    assert "No guild matches “zzz”." in nothing.text


async def test_guilds_ask_for_the_raid_the_visitor_chose_and_reject_an_unknown_one() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/raids":
            return httpx.Response(200, json=[OLD_RAID, RAID])
        return httpx.Response(200, json=progress(progress_row()))

    async with site_for(handler) as site:
        chosen = await site.get("/wow/guilds", params={"raid": "old-raid"})
        unknown = await site.get("/wow/guilds", params={"raid": "<x>"})

    assert chosen.status_code == 200
    assert seen[1].url.params["raid"] == "old-raid"
    assert unknown.status_code == 404
    assert len(seen) == 3  # the unknown raid is not sent to the API


async def test_a_page_says_so_when_the_api_does_not_answer() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    async with site_for(handler) as site:
        response = await site.get("/wow/guilds")

    assert response.status_code == 502
    assert "not answering" in response.text


async def test_rank_sends_the_filters_in_the_form_the_api_expects() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = {"season": "s", "total": 1, "cutoffs": {"eu": 3200.0}, "entries": [ranked("Aaa")]}
        return httpx.Response(200, json=body)

    params = {"class": " mage ", "spec": "FROST", "role": "dps", "rio": "0", "top": "5",
              "guilds": "Фортеця, none, all"}  # fmt: skip
    async with site_for(handler) as site:
        response = await site.get("/wow/rank", params=params)

    sent = seen[0].url.params
    assert sent.get_list("guild") == ["Фортеця"]
    assert sent["guildless"] == "true"
    assert sent["class_name"] == "Mage"
    assert sent["spec"] == "Frost"
    assert (sent["role"], sent["min_score"], sent["limit"]) == ("dps", "0", "5")
    assert "<strong>Aaa</strong>" in response.text
    assert "EU 3200" in response.text


@pytest.mark.parametrize(
    ("params", "sentence"),
    [
        ({"spec": "Frost"}, "Choose a class to filter by a spec."),
        ({"class": "Death Knight", "spec": "Holy"}, "Death Knight has no spec 'Holy'."),
        ({"class": "<jedi>"}, "Unknown class '<jedi>'."),
        ({"top": "999"}, "Top must be from 1 to 50."),
        ({"rio": "abc"}, "Minimal rating must be a whole number."),
        ({"role": "bard"}, "Role must be one of"),
    ],
)
async def test_rank_explains_a_wrong_filter_without_asking_the_api(
    params: dict[str, str], sentence: str
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("the API must not be asked")

    async with site_for(handler) as site:
        response = await site.get("/wow/rank", params=params)

    assert response.status_code == 200
    assert sentence in html.unescape(response.text)


async def test_rank_shows_what_the_api_explains() -> None:
    detail = {"detail": "unknown season 'x'"}
    table = {"/characters/ranking": httpx.Response(422, json=detail)}
    async with site_for(routes(table)) as site:
        response = await site.get("/wow/rank")

    assert response.status_code == 200
    assert "unknown season 'x'" in html.unescape(response.text)


async def test_tournament_lists_the_categories_that_have_players() -> None:
    body = {
        "season": "s",
        "guild_name": "Фортеця",
        "categories": [
            {"key": "tank", "entries": []},
            {"key": "healer", "entries": [ranked("Heal", class_name="Priest", active_spec="Holy")]},
        ],
    }
    async with site_for(routes({"/tournament": body})) as site:
        response = await site.get("/wow/tournament", params={"format": "nonsense", "top": "x"})

    assert "<h2>Healers</h2>" in response.text
    assert "<h2>Tanks</h2>" not in response.text
    assert "Holy Priest" in response.text


async def test_tournament_says_what_the_api_says_when_the_guild_is_missing() -> None:
    table = {"/tournament": httpx.Response(404, json={"detail": "guild not found"})}
    async with site_for(routes(table)) as site:
        response = await site.get("/wow/tournament")

    assert response.status_code == 200
    assert "guild not found" in response.text


async def test_uwf_views_follow_the_rules_of_the_bots() -> None:
    kills = [
        kill("Old", 10, expansion="Dragonflight", season=1),
        kill("First", 100, season=1),  # the API gives the best world rank first in a season
        kill("Old", 200, season=1, renamed_to_name="New", renamed_to_realm_slug="hellscream"),
    ]
    async with site_for(routes({"/uwf": kills})) as site:
        results = await site.get("/wow/uwf")
        one = await site.get("/wow/uwf", params={"expansion": " dragonflight "})
        champions = await site.get("/wow/uwf", params={"view": "champions"})
        stats = await site.get("/wow/uwf", params={"view": "stats"})
        nothing = await site.get("/wow/uwf", params={"season": "9"})

    assert results.text.index("Midnight · Season 1") < results.text.index("Dragonflight · Season 1")
    assert "→ New, Hellscream" in results.text
    assert "Midnight · Season 1" not in one.text
    assert '<strong>First</strong></td><td class="num">1</td>' in champions.text
    assert 'class="num">2</td><td class="num">1</td>' in stats.text  # Old: 2 entries, best place 1
    assert "Nothing found." in nothing.text


async def test_the_pages_work_with_the_real_api(client: AsyncClient, session: AsyncSession) -> None:
    fortress = await add_guild(session, "Фортеця")
    await add_player(
        session, "Aaa", guild_id=fortress, class_name="Mage", spec="Frost",
        score_all=3300, score_dps=3300, score_spec_2=3300,
    )  # fmt: skip
    await set_cutoff(session, "eu", 3200)
    await import_kills(
        session,
        [
            UwfKillCreate(
                expansion="Midnight",
                season=1,
                boss="Boss",
                realm="hellscream",
                guild_name="First",
                world_rank=1,
            )
        ],
    )
    await session.commit()

    async with site_over(client) as site:
        guilds = await site.get("/wow/guilds")
        rank = await site.get("/wow/rank", params={"rio": "0"})
        tournament = await site.get("/wow/tournament")
        uwf = await site.get("/wow/uwf")

    assert guilds.status_code == 200
    assert "<strong>Aaa</strong>" in rank.text
    assert "3300.0 🏆" in rank.text
    assert tournament.status_code == 200
    assert "<strong>Aaa</strong>" in tournament.text
    assert "<strong>First</strong>" in uwf.text
