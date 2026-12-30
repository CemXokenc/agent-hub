"""The pages of the website, over a faked API (edge cases) and over the real one (the contract)."""

import html
import re
from datetime import datetime
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.wow.models import CharacterScoreHistory
from app.modules.wow.schemas import UwfKillCreate
from app.modules.wow.service import get_or_create_season, record_scores
from app.modules.wow.uwf import import_kills
from tests.ranking_data import SEASON, add_guild, add_player, set_cutoff
from tests.web.helpers import (
    OLD_RAID,
    RAID,
    guild,
    kill,
    progress,
    progress_row,
    ranked,
    routes,
    site_for,
    site_over,
    with_guild_lists,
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

    params = {"class": " mage ", "spec": "FROST", "role": "dps", "page": "1",
              "guilds": "Фортеця, none, all"}  # fmt: skip
    async with site_for(with_guild_lists(handler)) as site:
        response = await site.get("/wow/rank", params=params)

    sent = seen[0].url.params
    assert sent.get_list("guild") == ["Фортеця"]
    assert sent["guildless"] == "true"
    assert sent["class_name"] == "Mage"
    assert sent["spec"] == "Mage:Frost"
    assert (sent["role"], sent["limit"], sent["offset"]) == ("dps", "20", "0")
    assert "<strong>Aaa</strong>" in response.text
    assert "EU 3200" in response.text


@pytest.mark.parametrize(
    ("params", "sentence"),
    [
        ({"spec": "Frost"}, "A spec needs a class."),
        ({"class": "Death Knight", "spec": "Holy"}, "Death Knight has no spec 'Holy'."),
        ({"class": "<jedi>"}, "Unknown class '<jedi>'."),
        ({"role": "bard"}, "Unknown role 'bard'."),
    ],
)
async def test_rank_explains_a_wrong_filter_without_asking_for_a_ranking(
    params: dict[str, str], sentence: str
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("the ranking must not be asked")

    async with site_for(with_guild_lists(handler)) as site:
        response = await site.get("/wow/rank", params=params)

    assert response.status_code == 200
    assert sentence in html.unescape(response.text)


async def test_rank_shows_what_the_api_explains() -> None:
    detail = {"detail": "unknown season 'x'"}
    table = {"/characters/ranking": httpx.Response(422, json=detail)}
    async with site_for(with_guild_lists(routes(table))) as site:
        response = await site.get("/wow/rank")

    assert response.status_code == 200
    assert "unknown season 'x'" in html.unescape(response.text)


@pytest.mark.parametrize(
    ("asked", "shown", "offsets"), [("2", 2, ["20"]), ("99", 3, ["1960", "40"])]
)
async def test_the_rank_page_is_paged_and_keeps_the_filters(
    asked: str, shown: int, offsets: list[str]
) -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        offset = request.url.params["offset"]
        seen.append(offset)
        entries = [ranked("Aaa")] if int(offset) < 45 else []  # 45 characters: 3 pages
        body = {"season": "s", "total": 45, "cutoffs": {}, "entries": entries}
        return httpx.Response(200, json=body)

    async with site_for(with_guild_lists(handler)) as site:
        response = await site.get("/wow/rank", params={"role": "dps", "page": asked})

    text = html.unescape(response.text)
    assert seen == offsets  # a page beyond the end asks again for the last one
    assert f"Page {shown} of 3" in text
    assert f'<td class="num">{(shown - 1) * 20 + 1}</td>' in text
    previous = "&page=2" if shown == 3 else ""  # the first page has no `page`
    assert f'href="/wow/rank?role=dps{previous}"' in text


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
        response = await site.get("/wow/tournament", params={"format": "nonsense"})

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
    new_url = "https://raider.io/guilds/eu/hellscream/New"
    assert f'→ <a class="raider-io" href="{new_url}">New</a>, Hellscream' in results.text
    for page in (champions, stats):  # a renamed guild: the shown name, the latest page
        assert f'href="{new_url}"><strong>Old</strong>' in page.text
    assert "Midnight · Season 1" not in one.text
    # Old: 1st in Dragonflight and 2nd in Midnight; First: 1st in Midnight. Old has more silver.
    assert cells_after(champions.text, "Old") == ["1", "1", DASH]
    assert cells_after(champions.text, "First") == ["1", DASH, DASH]
    assert "🥇 1st" in champions.text
    assert champions.text.index("<strong>Old</strong>") < champions.text.index(
        "<strong>First</strong>"
    )
    assert cells_after(stats.text, "Old") == ["1", "2"]  # best place 1, two entries
    assert "Cutting Edges</th>" in stats.text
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
        rank = await site.get("/wow/rank")
        tournament = await site.get("/wow/tournament")
        uwf = await site.get("/wow/uwf")

    assert guilds.status_code == 200
    assert "<strong>Aaa</strong>" in rank.text
    assert "3300.0 🏆" in rank.text
    assert 'data-value="Фортеця"' in rank.text
    assert tournament.status_code == 200
    assert "<strong>Aaa</strong>" in tournament.text
    assert "<strong>First</strong>" in uwf.text


async def test_the_rank_page_shows_the_weekly_gain(
    client: AsyncClient, session: AsyncSession
) -> None:
    character_id = await add_player(
        session, "Aaa", guild_id=None, class_name="Mage", spec="Frost", score_all=3000
    )
    # Date the first snapshot long before any reset, then raise the score.
    await session.execute(update(CharacterScoreHistory).values(recorded_at=datetime(2000, 1, 1)))
    season_id = await get_or_create_season(session, game_version="retail", slug=SEASON)
    await record_scores(
        session, character_id=character_id, season_id=season_id, scores={"score_all": 3054.2}
    )
    await session.commit()

    async with site_over(client) as site:
        rank = await site.get("/wow/rank")

    assert '3054.2 <span class="muted">(+54.2)</span>' in rank.text


DASH = "\N{EN DASH}"  # what the page shows for an unknown value


def cells_after(page: str, name: str) -> list[str]:
    """The texts of the cells that follow the guild's name in its table row."""
    row = re.search(rf"<strong>{name}</strong></a></td>(.*?)</tr>", page, re.S)
    assert row is not None, name
    return re.findall(r"<td[^>]*>([^<]*)</td>", row[1])


def _many_guilds(count: int) -> Any:
    rows = [progress_row(guild_name=f"Guild {n:02d}") for n in range(1, count + 1)]
    return progress(*rows)


async def test_guilds_are_shown_twenty_to_a_page_with_the_place_in_the_whole_ranking() -> None:
    table: dict[str, Any] = {"/raids": [RAID], "/raids/progress": _many_guilds(45)}
    async with site_for(routes(table)) as site:
        first = await site.get("/wow/guilds")
        last = await site.get("/wow/guilds", params={"page": "3"})
        beyond = await site.get("/wow/guilds", params={"page": "99"})
        garbage = await site.get("/wow/guilds", params={"page": "-5"})

    assert first.text.count("<strong>Guild") == 20
    assert "Page 1 of 3" in first.text
    assert "← Previous" in first.text
    assert 'hx-get="/wow/guilds?raid=raid&amp;page=2"' in first.text
    assert last.text.count("<strong>Guild") == 5
    assert '<td class="num">45</td>' in last.text  # the place, not the position on the page
    assert "Page 3 of 3" in last.text
    assert beyond.text.count("<strong>Guild") == 5  # a page beyond the end is the last page
    assert "Page 3 of 3" in beyond.text
    assert "Page 1 of 3" in garbage.text


async def test_guild_pages_link_to_the_first_and_the_last_page() -> None:
    table: dict[str, Any] = {"/raids": [RAID], "/raids/progress": _many_guilds(45)}
    async with site_for(routes(table)) as site:
        first = await site.get("/wow/guilds", params={"q": "guild"})
        middle = await site.get("/wow/guilds", params={"q": "guild", "page": "2"})
        last = await site.get("/wow/guilds", params={"q": "guild", "page": "3"})

    to_first = 'href="/wow/guilds?raid=raid&amp;q=guild"'
    to_last = 'href="/wow/guilds?raid=raid&amp;q=guild&amp;page=3"'
    assert '<span class="muted">⇤ First</span>' in first.text
    assert f"{to_last} hx-get=" in first.text
    assert f"{to_first} hx-get=" in middle.text
    assert f"{to_last} hx-get=" in middle.text
    assert f"{to_first} hx-get=" in last.text
    assert '<span class="muted">Last ⇥</span>' in last.text


async def test_guilds_can_show_the_whole_list_and_go_back_to_pages() -> None:
    table: dict[str, Any] = {"/raids": [RAID], "/raids/progress": _many_guilds(45)}
    async with site_for(routes(table)) as site:
        everything = await site.get("/wow/guilds", params={"all": "1"})
        first = await site.get("/wow/guilds")

    assert everything.text.count("<strong>Guild") == 45
    assert "All 45 guilds" in everything.text
    assert "Show by pages" in everything.text
    assert 'name="all" value="1"' in everything.text  # a search keeps the whole list
    assert "Show all" in first.text
    assert 'hx-get="/wow/guilds?raid=raid&amp;all=1"' in first.text


async def test_the_search_filters_before_the_pages_and_a_short_list_has_no_pager() -> None:
    table: dict[str, Any] = {"/raids": [RAID], "/raids/progress": _many_guilds(45)}
    async with site_for(routes(table)) as site:
        found = await site.get("/wow/guilds", params={"q": "guild 4"})

    assert found.text.count("<strong>Guild") == 6  # 40..45
    assert "Page " not in found.text
    assert "6 guilds found" in found.text


async def test_the_polled_table_asks_for_the_page_the_visitor_is_on() -> None:
    table: dict[str, Any] = {"/raids": [RAID], "/raids/progress": _many_guilds(45)}
    async with site_for(routes(table)) as site:
        response = await site.get("/wow/guilds", params={"page": "2", "q": "guild"})

    assert 'id="table" hx-get="/wow/guilds?raid=raid&amp;q=guild&amp;page=2"' in response.text


async def test_only_the_specs_of_the_chosen_classes_are_shown_and_enabled() -> None:
    table: dict[str, Any] = {
        "/characters/ranking": {"season": None, "total": 0, "cutoffs": {}, "entries": []}
    }
    async with site_for(with_guild_lists(routes(table))) as site:
        response = await site.get("/wow/rank?class=Mage&class=Priest&spec=Mage:Frost")

    page = response.text
    assert 'value="Mage:Frost" data-role="dps" checked> Frost' in page
    assert 'value="Priest:Holy" data-role="healer"> Holy' in page
    assert 'value="Paladin:Holy" data-role="healer" disabled> Holy' in page
    assert 'data-class="Paladin" hidden>' in page
    assert 'value="tank" disabled> Tank' in page  # neither Frost nor Priest can tank
    assert 'value="healer"> Healer' in page


async def test_several_boxes_reach_the_api_and_stay_in_the_pager_links() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = {"season": "s", "total": 45, "cutoffs": {}, "entries": [ranked("Aaa")]}
        return httpx.Response(200, json=body)

    async with site_for(with_guild_lists(handler)) as site:
        response = await site.get("/wow/rank?class=Druid&class=Mage&role=tank&role=healer")

    sent = seen[0].url.params
    assert sent.get_list("class_name") == ["Druid", "Mage"]
    assert sent.get_list("role") == ["tank", "healer"]
    assert "class=Druid&amp;class=Mage&amp;role=tank&amp;role=healer&amp;page=2" in response.text
    assert "best of selected" in response.text


async def test_the_rank_form_has_a_reset_link_and_loads_its_script() -> None:
    table: dict[str, Any] = {
        "/characters/ranking": {"season": None, "total": 0, "cutoffs": {}, "entries": []}
    }
    async with site_for(with_guild_lists(routes(table))) as site:
        response = await site.get("/wow/rank", params={"role": "dps"})
        script = await site.get("/static/rank.js")

    assert '<a class="button" href="/wow/rank">Reset</a>' in response.text
    assert '<script src="/static/rank.js" defer></script>' in response.text
    assert script.status_code == 200


async def test_a_character_row_gets_the_colour_of_its_class() -> None:
    entries = [ranked("Mia", class_name="Priest"), ranked("Odd", class_name="<b>x</b>")]
    body = {"season": "s", "total": 2, "cutoffs": {}, "entries": entries}
    async with site_for(with_guild_lists(routes({"/characters/ranking": body}))) as site:
        response = await site.get("/wow/rank")

    assert '<tr class="c-priest">' in response.text
    assert '<tr class="">' in response.text  # an unknown class gets no colour
    assert "<b>x</b>" not in response.text


async def test_four_role_blocks_get_their_own_layout() -> None:
    def block(key: str) -> dict[str, Any]:
        return {"key": key, "entries": [ranked("P", class_name="Mage")]}

    four = {
        "season": "s",
        "guild_name": "G",
        "categories": [block(k) for k in ("tank", "healer", "melee", "ranged")],
    }
    three = {
        "season": "s",
        "guild_name": "G",
        "categories": [block(k) for k in ("tank", "healer", "dps")],
    }
    async with site_for(routes({"/tournament": four})) as site:
        four_page = await site.get("/wow/tournament", params={"format": "four_roles"})
    async with site_for(routes({"/tournament": three})) as site:
        three_page = await site.get("/wow/tournament")

    assert 'class="cards cards-4"' in four_page.text
    assert 'class="cards cards-3"' in three_page.text
    assert '<tr class="c-mage">' in four_page.text


async def test_uwf_results_are_one_table_with_a_header_row_per_season_and_dashes() -> None:
    kills = [
        kill("Old", 1, expansion="Dragonflight", season=1),
        kill("Now", 1, season=1, progress="9/9 M", pulls=486),
    ]
    async with site_for(routes({"/uwf": kills})) as site:
        response = await site.get("/wow/uwf")

    page = response.text
    assert page.count("<table") == 1
    assert page.count('class="season-row"') == 2
    assert page.count("<thead>") == 1
    assert "<td>9/9 M</td>" in page
    assert page.count(f"<td>{DASH}</td>") == 1  # no progress for the old season
    assert f'<td class="num">{DASH}</td>' in page  # no pulls


async def test_names_link_to_raider_io_with_everything_encoded() -> None:
    table: dict[str, Any] = {
        "/raids": [RAID],
        "/raids/progress": progress(progress_row(guild_name="Нехай Щастить")),
        "/characters/ranking": {
            "season": "s",
            "total": 1,
            "cutoffs": {},
            "entries": [ranked("Ròguè", realm_slug="pozzo-delleternità")],
        },
        "/uwf": [kill('A"B (x)', 1)],
        "/guilds": [],
    }
    async with site_for(routes(table)) as site:
        guilds = await site.get("/wow/guilds")
        rank = await site.get("/wow/rank")
        uwf = await site.get("/wow/uwf")

    guild = "%D0%9D%D0%B5%D1%85%D0%B0%D0%B9%20%D0%A9%D0%B0%D1%81%D1%82%D0%B8%D1%82%D1%8C"
    assert f'href="https://raider.io/guilds/eu/tarren-mill/{guild}"' in guilds.text
    character = "pozzo-delleternit%C3%A0/R%C3%B2gu%C3%A8"
    assert f'href="https://raider.io/characters/eu/{character}"' in rank.text
    assert 'href="https://raider.io/guilds/eu/hellscream/A%22B%20%28x%29"' in uwf.text


async def test_the_header_has_the_main_row_everywhere_and_the_wow_row_in_its_section() -> None:
    async with site_for(routes({"/raids": [RAID], "/uwf": []})) as site:
        home = (await site.get("/")).text
        uwf = (await site.get("/wow/uwf")).text

    assert '<a href="/" aria-current="page">Home</a>' in home
    assert '<a href="/api">API</a>' in home
    assert 'aria-label="WoW"' not in home
    assert '<a href="/wow" aria-current="true">WoW</a>' in uwf
    assert '<a href="/wow/uwf" aria-current="page">UWF</a>' in uwf


async def test_the_wow_address_leads_to_the_guilds() -> None:
    async with site_for(routes({})) as site:
        response = await site.get("/wow")

    assert response.status_code == 307
    assert response.headers["location"] == "/wow/guilds"


async def test_the_guild_field_offers_guilds_by_progress_and_keeps_the_chosen_names() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = {"season": "s", "total": 45, "cutoffs": {}, "entries": [ranked("Aaa")]}
        return httpx.Response(200, json=body)

    api = with_guild_lists(
        handler,
        guilds=[guild("Alpha"), guild("Grim"), guild('<b>"x"')],
        rows=[progress_row(guild_name="Grim")],
    )
    async with site_for(api) as site:
        response = await site.get("/wow/rank", params={"guilds": "all, Grim, none, "})
        everyone = await site.get("/wow/rank")

    offered = [html.unescape(v) for v in re.findall(r'data-value="([^"]*)"', response.text)]
    assert offered == ["none", "Grim", '<b>"x"', "Alpha"]
    assert "3/9 H" in response.text
    assert "<b>" not in response.text
    assert 'value="Grim,none"' in response.text
    assert 'name="guilds" value=""' in everyone.text
    assert seen[0].url.params.get_list("guild") == ["Grim"]
    assert "guilds=Grim%2Cnone&amp;page=2" in response.text
