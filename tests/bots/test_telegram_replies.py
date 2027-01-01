"""Telegram bot replies: a faked API for edge cases, the real app for the contract."""

import html
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.bots.common.constants import (
    DISCORD_BOT_INVITE_URL,
    FOREVER_GUILDS_TITLE,
    FOREVER_INCOMPLETE_PULLS_NOTE,
    FOREVER_NO_RAID_OPTION,
    POWERED_BY,
    SITE_URL,
    SOURCE_CODE_URL,
    TELEGRAM_BOT_URL,
)
from app.bots.telegram_bot.constants import MAX_LINES, MAX_MESSAGE_LENGTH
from app.bots.telegram_bot.replies import (
    HELP_TEXT,
    START_TEXT,
    guilds_reply,
    paginate,
    rank_reply,
    render_page,
    render_separate,
    tournament_reply,
    uwf_reply,
)
from app.clients.api import ApiClient
from app.modules.wow.raid_progress import upsert_raid_progress
from app.modules.wow.raids import CURRENT_RAID, RaidDifficulty
from app.modules.wow.schemas import GuildCreate, UwfKillCreate
from app.modules.wow.service import upsert_guild
from app.modules.wow.uwf import import_kills
from tests.bots.links import plain
from tests.ranking_data import add_guild, add_player, add_player_with, set_cutoff
from tests.web.helpers import forever_entry, forever_progress

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
RAID = {"slug": "raid", "name": "The Raid", "is_current": True}
OLD_RAID = {"slug": "old-raid", "name": "The Old Raid", "is_current": False}


def fake_api(handler: Any) -> ApiClient:
    transport = httpx.MockTransport(handler)
    return ApiClient(httpx.AsyncClient(transport=transport, base_url="http://api"))


def always(body: Any) -> ApiClient:
    return fake_api(lambda _: httpx.Response(200, json=body))


def progress(**entry: Any) -> dict[str, Any]:
    """A raid progress answer of the API with one guild (override fields with keywords)."""
    row = {
        "guild_name": "Grim",
        "region": "eu",
        "realm_slug": "tarren-mill",
        "difficulty": "heroic",
        "bosses_killed": 3,
        "bosses_total": 9,
        "world_rank": 120,
        "pulls": 45,
        "best_percent": 12.5,
    }
    return {
        "raid": RAID,
        "total": 1,
        "updated_at": "2026-12-17T11:48:00Z",
        "entries": [{**row, **entry}],
    }


async def test_guilds_reply_shows_progress_rank_pulls_and_best_percent() -> None:
    reply = await guilds_reply(always(progress()), limit=10, now=NOW)

    assert reply.title == "Guilds · The Raid"
    assert tuple(map(plain, reply.pages)) == (
        "1. <b>Grim</b>, Tarren Mill, 3/9 H, 120 rank, 45 pulls, 12.5% best",
    )
    assert reply.summary == "Updated 12 min ago"
    assert plain(render_page(reply, 0)) == (
        "<b>Guilds · The Raid</b>\n\n"
        "1. <b>Grim</b>, Tarren Mill, 3/9 H, 120 rank, 45 pulls, 12.5% best\n\n"
        "<i>Updated 12 min ago</i>"
    )


@pytest.mark.parametrize(
    ("difficulty", "killed", "marked"),
    [("mythic", 9, True), ("mythic", 8, False), ("heroic", 9, False)],
)
async def test_guilds_reply_marks_a_full_mythic_clear_before_the_name(
    difficulty: str, killed: int, marked: bool
) -> None:
    body = progress(difficulty=difficulty, bosses_killed=killed, pulls=None, best_percent=None)

    reply = await guilds_reply(always(body), limit=10, now=NOW)

    assert reply.pages[0].startswith("1. 🏆 ") is marked
    assert reply.pages[0].count("🏆") == int(marked)


async def test_guilds_reply_is_paginated_and_every_message_fits_telegram() -> None:
    body = progress()
    body["entries"] = [
        {**body["entries"][0], "guild_name": f"Guild {n} " + "x" * 40} for n in range(45)
    ]
    body["total"] = 45

    reply = await guilds_reply(always(body), limit=200, now=NOW)

    # The links count towards the room of a message, so long names give fewer than 20 lines.
    lines = [line for page in reply.pages for line in plain(page).splitlines()]
    assert [line.split(".")[0] for line in lines] == [str(n) for n in range(1, 46)]
    assert all(len(render_page(reply, n)) <= MAX_MESSAGE_LENGTH for n in range(len(reply.pages)))


async def test_guild_names_cannot_inject_html() -> None:
    body = progress(guild_name="<b>a</b> & <script>")

    reply = await guilds_reply(always(body), limit=10, now=NOW)

    assert "&lt;b&gt;a&lt;/b&gt; &amp; &lt;script&gt;" in reply.pages[0]
    assert "<script>" not in render_page(reply, 0)


async def test_guilds_reply_leaves_out_what_is_unknown() -> None:
    body = progress(difficulty="mythic", world_rank=None, pulls=None, best_percent=None)

    reply = await guilds_reply(always(body), limit=10, now=NOW)

    assert tuple(map(plain, reply.pages)) == ("1. <b>Grim</b>, Tarren Mill, 3/9 M",)


async def test_guilds_reply_without_data() -> None:
    empty = {**progress(), "total": 0, "updated_at": None, "entries": []}

    reply = await guilds_reply(always(empty), limit=10, now=NOW)

    assert reply.pages == ("No guild has progress in this raid yet.",)
    assert reply.summary is None


@pytest.mark.parametrize("typed", ["old-raid", "The Old Raid", " the old RAID "])
async def test_a_raid_is_found_by_its_slug_or_its_name(typed: str) -> None:
    asked: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/raids":
            return httpx.Response(200, json=[OLD_RAID, RAID])
        asked.append(dict(request.url.params))
        return httpx.Response(200, json=progress())

    await guilds_reply(fake_api(handler), raid=typed, limit=5, now=NOW)

    assert asked == [{"raid": "old-raid", "limit": "5"}]


async def test_an_unknown_raid_lists_the_raids_without_asking_for_progress() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/raids", "the progress must not be asked"
        return httpx.Response(200, json=[OLD_RAID, RAID])

    reply = await guilds_reply(fake_api(handler), raid="nope", limit=5, now=NOW)

    assert reply.pages == ("Unknown raid. Raids: The Raid, The Old Raid.",)


def test_pages_respect_the_room_and_the_line_limit() -> None:
    long_lines = paginate(["x" * 1000] * 10, header="Season", room=4000)
    short_lines = paginate(["x"] * (MAX_LINES + 1), room=4000)

    assert all(len(page) <= 4000 for page in long_lines)
    assert all(page.startswith("Season\n") for page in long_lines)
    assert "".join(long_lines).count("x") == 10_000
    assert [len(page.splitlines()) for page in short_lines] == [MAX_LINES, 1]


def test_help_lists_the_commands_the_example_and_the_source_code_link() -> None:
    assert len(HELP_TEXT) <= MAX_MESSAGE_LENGTH
    assert all(f"<b>/{name}</b>" in HELP_TEXT for name in ("guilds", "uwf", "rank", "tournament"))
    assert "/about_us" not in HELP_TEXT
    assert "/rules" not in HELP_TEXT
    assert f'<a href="{SITE_URL}">Website</a>' in HELP_TEXT
    assert f"Powered by {POWERED_BY}" in HELP_TEXT
    assert f'<a href="{SOURCE_CODE_URL}">Source code</a>' in HELP_TEXT
    assert f'<a href="{TELEGRAM_BOT_URL}">Telegram bot</a>' in HELP_TEXT
    # The "&" of the invite link is escaped inside the attribute.
    assert f'<a href="{html.escape(DISCORD_BOT_INVITE_URL)}">Discord bot</a>' in HELP_TEXT
    assert "/rank class=mage" in HELP_TEXT
    assert "/help" in START_TEXT


async def test_replies_work_with_the_real_api(client: AsyncClient, session: AsyncSession) -> None:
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

    results = await uwf_reply(api)
    older = await uwf_reply(api, expansion=" dragonflight ")
    champions = await uwf_reply(api, view="champions")
    stats = await uwf_reply(api, view="stats")
    nothing = await uwf_reply(api, season=9)

    newest, oldest = results.pages
    assert newest.startswith("<b>Midnight · Season 1</b> - Midnight Falls")
    assert newest.index("First") < newest.index("Old")
    assert "200 rank → New" in plain(newest)
    assert '→ <a href="https://raider.io/guilds/eu/hellscream/New">New</a>' in newest
    assert results.summary == "Newest season first"
    assert older.separate
    assert older.pages == (oldest,)
    assert plain(champions.pages[0]).splitlines() == [
        "1. <b>Old</b> - 🥇 1 · 🥈 1 · 🥉 0",  # the same gold, more silver
        "2. <b>First</b> - 🥇 1 · 🥈 0 · 🥉 0",
    ]
    assert champions.title == "Ukrainian World First · Champions"
    assert plain(stats.pages[0]).startswith("1. <b>Old</b> - best place: 1, cutting edges: 2")
    assert nothing.pages == ("Nothing found.",)


async def test_an_expansion_is_one_message_per_season_oldest_first(
    client: AsyncClient, session: AsyncSession
) -> None:
    await import_kills(
        session,
        [
            UwfKillCreate(
                expansion="Midnight",
                season=season,
                boss=f"Boss {season}",
                realm="hellscream",
                guild_name=f"Guild {number:03}" + "x" * 25,
                world_rank=number,
            )
            for season in (3, 1, 2)
            for number in range(1, 101)
        ],
    )
    await session.commit()

    reply = await uwf_reply(ApiClient(client), expansion="midnight")
    messages = render_separate(reply)

    assert reply.separate
    assert [page.splitlines()[0] for page in reply.pages] == [
        "<b>Midnight · Season 1</b> - Boss 1",
        "<b>Midnight · Season 2</b> - Boss 2",
        "<b>Midnight · Season 3</b> - Boss 3",
    ]
    # 100 long lines per season cannot fit: every season is cut and says how much is missing.
    assert all(page.splitlines()[-1].startswith("… and ") for page in reply.pages)
    assert all(len(message) <= MAX_MESSAGE_LENGTH for message in messages)
    assert messages[0].startswith("<b>Ukrainian World First</b>\n\n")  # the title: first only
    assert "World First" not in messages[1]
    assert messages[-1].endswith("<i>Oldest season first</i>")  # the summary: last only


async def seed_scores(session: AsyncSession) -> None:
    fortress = await add_guild(session, "Фортеця")
    other = await add_guild(session, "<Other> & co")
    await add_player(
        session, "Aaa", guild_id=fortress, class_name="Mage", spec="Frost",
        score_all=3300, score_dps=3300, score_spec_2=3300,
    )  # fmt: skip
    await add_player(
        session, "Bbb", guild_id=other, class_name="Priest", spec="Holy",
        score_all=3000, score_healer=3000, score_spec_1=3000,
    )  # fmt: skip
    await add_player(
        session, "Ccc", guild_id=None, class_name="Warrior", spec="Arms",
        score_all=2500, score_dps=2500, score_spec_0=2500,
    )  # fmt: skip
    await add_player(
        session, "Ddd", guild_id=fortress, class_name="Druid", spec="Guardian",
        score_all=1500, score_tank=1500, score_spec_2=1500,
    )  # fmt: skip
    await set_cutoff(session, "eu", 3200, silver=2800)
    await session.commit()


async def test_rank_reply_marks_the_top_and_escapes_names(
    client: AsyncClient, session: AsyncSession
) -> None:
    await seed_scores(session)

    reply = await rank_reply(ApiClient(client))

    assert (
        '<b><a href="https://raider.io/characters/eu/howling-fjord/Aaa">Aaa</a></b>'
        in reply.pages[0]
    )
    lines = plain(reply.pages[0]).splitlines()
    assert lines[0] == "Class: all · Role: all · Guilds: all"
    assert lines[1] == "1. <b>Aaa</b> (Фортеця, Howling Fjord) - Frost Mage - RIO all: 3300.0 🏆"
    assert lines[2] == (
        "2. <b>Bbb</b> (&lt;Other&gt; &amp; co, Howling Fjord) - Holy Priest - RIO all: 3000.0 🎖️"
    )
    assert lines[3] == "3. <b>Ccc</b> (no guild, Howling Fjord) - Arms Warrior - RIO all: 2500.0"
    assert len(lines) == 5  # no minimal rating: Ddd is listed as well
    assert reply.summary == "season-mn-2\n🏆 top 0.1%: EU 3200\n🎖️ top 1%: EU 2800"
    assert not reply.separate


async def test_rank_reply_filters(client: AsyncClient, session: AsyncSession) -> None:
    await seed_scores(session)
    api = ApiClient(client)

    guilds = await rank_reply(api, guilds="фортеця, none")
    by_spec = await rank_reply(api, class_name="mage", spec="frost")
    by_role = await rank_reply(api, role="healer")
    nothing = await rank_reply(api, guilds="Nobody")

    names = [
        plain(line).split("<b>")[1].split("</b>")[0] for line in guilds.pages[0].splitlines()[1:]
    ]
    assert names == ["Aaa", "Ccc", "Ddd"]
    assert by_spec.pages[0].splitlines()[0].endswith("Class: Mage · Spec: frost · Guilds: all")
    assert "RIO frost: 3300.0" in by_spec.pages[0]
    assert "RIO healer: 3000.0" in by_role.pages[0]
    assert nothing.pages[0].startswith("Nothing found.")


async def test_rank_reply_explains_a_wrong_spec_without_asking_the_api() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("the API must not be asked")

    api = fake_api(handler)

    no_class = await rank_reply(api, spec="frost")
    wrong = await rank_reply(api, class_name="death knight", spec="holy")
    unknown = await rank_reply(api, class_name="<jedi>")

    assert no_class.pages == ("Choose a class to filter by a spec.",)
    assert wrong.pages == (
        "Death Knight has no spec 'holy'. Specs of Death Knight: Blood, Frost, Unholy.",
    )
    assert unknown.pages == ("Unknown class '&lt;jedi&gt;'.",)  # what the user typed is escaped


async def test_tournament_reply_has_a_page_per_role(
    client: AsyncClient, session: AsyncSession
) -> None:
    await seed_scores(session)
    api = ApiClient(client)

    reply = await tournament_reply(api, tournament_format="three_roles")
    four = await tournament_reply(api, tournament_format="four_roles")

    assert reply.title == "Tournament · Фортеця"
    # Bbb plays another guild, Ccc has none.
    assert reply.pages == (
        "<b>Tanks</b>\n1. Ddd - Guardian Druid - 1500.0",
        "<b>DPS</b>\n1. Aaa - Frost Mage - 3300.0",
    )
    assert [page.splitlines()[0] for page in four.pages] == [
        "<b>Tanks</b>",
        "<b>Ranged DPS</b>",
    ]
    assert reply.summary == "season-mn-2 · lowest rating: 1000"


async def test_every_tournament_role_is_a_page_of_twenty(
    client: AsyncClient, session: AsyncSession
) -> None:
    fortress = await add_guild(session, "Фортеця")
    roles = [
        ("Druid", "Guardian", "score_tank"),
        ("Priest", "Holy", "score_healer"),
        ("Death Knight", "Frost", "score_dps"),
        ("Mage", "Frost", "score_dps"),
    ]
    for class_name, spec, column in roles:
        for number in range(25):
            await add_player_with(
                session,
                f"{spec[:2]}{class_name[:2]}Player{number:02}",
                guild_id=fortress,
                class_name=class_name,
                spec=spec,
                scores={"score_all": 2000 + number, column: 2000 + number},
            )
    await session.commit()

    reply = await tournament_reply(ApiClient(client), tournament_format="four_roles")

    assert len(reply.pages) == reply.page_count == 4
    assert all(len(page.splitlines()) == 21 for page in reply.pages)  # a header and 20 players
    assert all(len(render_page(reply, i)) <= MAX_MESSAGE_LENGTH for i in range(4))


async def test_a_tournament_without_data_says_so(
    client: AsyncClient, session: AsyncSession
) -> None:
    await add_guild(session, "Фортеця")
    await session.commit()

    reply = await tournament_reply(ApiClient(client), tournament_format="three_roles")

    assert reply.pages == ("Nothing found.",)


async def test_guilds_reply_works_with_the_real_api(
    client: AsyncClient, session: AsyncSession
) -> None:
    for name, killed, rank in [("Second", 2, 50), ("First", 5, 90)]:
        guild = await upsert_guild(
            session, GuildCreate(region="eu", realm_slug="tarren-mill", name=name)
        )
        await upsert_raid_progress(
            session,
            guild_id=guild.id,
            raid_slug=CURRENT_RAID.slug,
            difficulty=RaidDifficulty.HEROIC,
            bosses_killed=killed,
            bosses_total=9,
            world_rank=rank,
            pulls=None,
            best_percent=None,
        )
    await session.commit()
    api = ApiClient(client)

    reply = await guilds_reply(api, limit=10)
    by_name = await guilds_reply(api, raid=CURRENT_RAID.name.upper(), limit=10)

    assert reply.title == f"Guilds · {CURRENT_RAID.name}"
    assert tuple(map(plain, reply.pages)) == (
        "1. <b>First</b>, Tarren Mill, 5/9 H, 90 rank\n"
        "2. <b>Second</b>, Tarren Mill, 2/9 H, 50 rank",
    )
    assert reply.summary is not None
    assert reply.summary.startswith("Updated ")
    assert by_name.pages == reply.pages  # the raid typed by its name is found in the real API


async def test_an_expansion_season_too_long_with_links_is_shown_without_them(
    client: AsyncClient, session: AsyncSession
) -> None:
    await import_kills(
        session,
        [
            UwfKillCreate(
                expansion="Midnight",
                season=season,
                boss="Boss",
                realm="hellscream",
                guild_name=f"Guild {number:02}",
                world_rank=number + 1,
            )
            for season, amount in ((1, 2), (2, 50))
            for number in range(amount)
        ],
    )
    await session.commit()

    reply = await uwf_reply(ApiClient(client), expansion="midnight")

    short, long = reply.pages
    assert '<a href="https://raider.io/guilds/eu/hellscream/Guild%2000">Guild 00</a>' in short
    assert "<a href" not in long
    assert "Guild 49" in long


async def test_a_long_ranking_loads_a_page_only_when_asked(
    client: AsyncClient, session: AsyncSession
) -> None:
    for number in range(45):
        await add_player_with(
            session,
            f"Player{number:02}",
            guild_id=None,
            class_name="Mage",
            spec="Frost",
            scores={"score_all": 3000 - number},
        )
    await session.commit()

    reply = await rank_reply(ApiClient(client))

    assert (len(reply.pages), reply.page_count) == (1, 3)
    assert len(render_page(reply, 0)) <= MAX_MESSAGE_LENGTH
    assert reply.load_page is not None
    last = plain(await reply.load_page(2)).splitlines()
    assert len(last) == 6  # the header and the players 41-45
    assert last[1].startswith("41. ") and "Player40" in last[1]


def forever_api() -> ApiClient:
    body = forever_progress(
        forever_entry(1, "Done", kills=[13, 9], cleared=True),
        forever_entry(2, "Almost", ruleset="normal", pulls=7, pulls_incomplete=True),
    )
    return always(body)


async def test_forever_guilds_have_the_cup_before_the_name_only_after_a_full_clear() -> None:
    reply = await guilds_reply(forever_api(), version="forever", limit=200, now=NOW)

    done, almost = reply.pages[0].split("\n")
    assert reply.title == f"{FOREVER_GUILDS_TITLE} · Tier 1"
    assert done.startswith("1. 🏆 <b>") and "PvP EU, HS 13/13, BD 9/9, 120 pulls" in done
    assert "🏆" not in almost and "PvE EU, HS 13/13, BD 8/9, 7* pulls" in almost
    assert reply.summary == FOREVER_INCOMPLETE_PULLS_NOTE


async def test_forever_guilds_have_no_raid_option() -> None:
    reply = await guilds_reply(forever_api(), version="forever", raid="x", limit=200)

    assert reply.pages == (FOREVER_NO_RAID_OPTION,)
