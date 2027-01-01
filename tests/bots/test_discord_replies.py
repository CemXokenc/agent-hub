"""Discord bot replies: a faked API for edge cases, the real app for the contract."""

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
    FOREVER_ONLY_TIER_OPTION,
    POWERED_BY,
    SITE_URL,
    SOURCE_CODE_URL,
    TELEGRAM_BOT_URL,
)
from app.bots.discord_bot import constants as discord_limits
from app.bots.discord_bot.constants import (
    EMBED_TOTAL_LIMIT,
    MAX_DESCRIPTION,
    MAX_LINES,
    UWF_PAD_WIDTH,
)
from app.bots.discord_bot.pagination import build_embeds
from app.bots.discord_bot.replies import (
    HELP_TEXT,
    guilds_reply,
    paginate,
    rank_reply,
    tournament_reply,
    uwf_reply,
)
from app.bots.telegram_bot import constants as telegram_limits
from app.clients.api import ApiClient, ApiError
from app.modules.wow.constants import RANKING_DEFAULT_LIMIT
from app.modules.wow.raid_progress import upsert_raid_progress
from app.modules.wow.raids import CURRENT_RAID, RaidDifficulty
from app.modules.wow.schemas import GuildCreate, UwfKillCreate
from app.modules.wow.service import track_guilds, upsert_guild
from app.modules.wow.uwf import import_kills
from tests.bots.links import plain
from tests.ranking_data import add_guild, add_player, add_player_with, set_cutoff
from tests.web.helpers import forever_entry, forever_progress


def fake_api(handler: httpx.MockTransport) -> ApiClient:
    return ApiClient(httpx.AsyncClient(transport=handler, base_url="http://api"))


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
        "raid": {"slug": "raid", "name": "The Raid", "is_current": True},
        "total": 1,
        "updated_at": "2026-12-16T20:00:00Z",
        "entries": [{**row, **entry}],
    }


NOW = datetime(2026, 12, 16, 20, 12, tzinfo=UTC)


async def test_guilds_reply_shows_progress_rank_pulls_and_best_percent() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=progress()))

    reply = await guilds_reply(fake_api(transport), limit=10, now=NOW)

    assert reply.title == "Guilds · The Raid"
    assert tuple(map(plain, reply.pages)) == (
        "1. **Grim**, Tarren Mill, 3/9 H, 120 rank, 45 pulls, 12.5% best",
    )
    assert reply.summary == "Updated 12 min ago"


@pytest.mark.parametrize(
    ("difficulty", "killed", "marked"),
    [("mythic", 9, True), ("mythic", 8, False), ("heroic", 9, False)],
)
async def test_guilds_reply_marks_a_full_mythic_clear_before_the_name(
    difficulty: str, killed: int, marked: bool
) -> None:
    row = progress(difficulty=difficulty, bosses_killed=killed, pulls=None, best_percent=None)
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=row))

    reply = await guilds_reply(fake_api(transport), limit=10, now=NOW)

    assert reply.pages[0].startswith("1. 🏆 ") is marked
    assert reply.pages[0].count("🏆") == int(marked)


async def test_guilds_reply_is_paginated_when_there_are_many_guilds() -> None:
    body = progress()
    body["entries"] = [{**body["entries"][0], "guild_name": f"Guild {n}"} for n in range(45)]
    body["total"] = 45
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=body))

    reply = await guilds_reply(fake_api(transport), limit=200, now=NOW)

    assert len(reply.pages) == 3  # 20 + 20 + 5 lines
    assert plain(reply.pages[1]).startswith("21. **Guild 20**")
    assert reply.summary == "Updated 12 min ago"


async def test_guilds_reply_leaves_out_what_is_unknown() -> None:
    row = progress(difficulty="mythic", world_rank=None, pulls=None, best_percent=None)
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=row))

    reply = await guilds_reply(fake_api(transport), limit=10, now=NOW)

    assert tuple(map(plain, reply.pages)) == ("1. **Grim**, Tarren Mill, 3/9 M",)


async def test_guilds_reply_asks_for_the_raid_and_says_how_many_are_cut() -> None:
    seen: list[httpx.QueryParams] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.params)
        return httpx.Response(200, json={**progress(), "total": 40})

    reply = await guilds_reply(fake_api(httpx.MockTransport(handler)), raid="x", limit=1, now=NOW)

    assert dict(seen[0]) == {"raid": "x", "limit": "1"}
    assert reply.summary == "Showing 1 of 40 · Updated 12 min ago"


async def test_guild_names_cannot_inject_markdown() -> None:
    transport = httpx.MockTransport(
        lambda _: httpx.Response(200, json=progress(guild_name="**a**_b_"))
    )

    reply = await guilds_reply(fake_api(transport), limit=10, now=NOW)

    assert r"\*\*a\*\*\_b\_" in reply.pages[0]


async def test_guilds_reply_without_data() -> None:
    empty = {**progress(), "total": 0, "updated_at": None, "entries": []}
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=empty))

    reply = await guilds_reply(fake_api(transport), limit=10, now=NOW)

    assert reply.pages == ("No guild has progress in this raid yet.",)
    assert reply.summary is None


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

    reply = await guilds_reply(ApiClient(client), limit=10)

    assert reply.title == f"Guilds · {CURRENT_RAID.name}"
    assert tuple(map(plain, reply.pages)) == (
        "1. **First**, Tarren Mill, 5/9 H, 90 rank\n2. **Second**, Tarren Mill, 2/9 H, 50 rank",
    )
    assert reply.summary is not None
    assert reply.summary.startswith("Updated ")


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
        await guilds_reply(api, limit=10)
    with pytest.raises(ApiError):
        await uwf_reply(api)


async def test_an_unreachable_api_is_an_api_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(ApiError):
        await guilds_reply(fake_api(httpx.MockTransport(handler)), limit=10)


def test_pages_respect_both_discord_limits() -> None:
    long_lines = paginate(["x" * 1000] * 10, header="Season")
    short_lines = paginate(["x"] * (MAX_LINES + 1))

    assert all(len(page) <= MAX_DESCRIPTION for page in long_lines)
    assert all(page.startswith("Season\n") for page in long_lines)
    assert "".join(long_lines).count("x") == 10_000
    assert [len(page.splitlines()) for page in short_lines] == [MAX_LINES, 1]
    assert len(HELP_TEXT) <= MAX_DESCRIPTION


def test_help_lists_the_commands_and_the_source_code_link() -> None:
    assert all(f"**/{name}**" in HELP_TEXT for name in ("guilds", "uwf", "rank", "tournament"))
    assert "/about_us" not in HELP_TEXT
    assert "/rules" not in HELP_TEXT
    assert f"Website: {SITE_URL}" in HELP_TEXT
    assert f"Powered by {POWERED_BY}" in HELP_TEXT
    assert f"Source code: {SOURCE_CODE_URL}" in HELP_TEXT
    assert f"Telegram bot: {TELEGRAM_BOT_URL}" in HELP_TEXT
    assert f"Discord bot: {DISCORD_BOT_INVITE_URL}" in HELP_TEXT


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

    results = await uwf_reply(api)
    older = await uwf_reply(api, expansion=" dragonflight ")
    champions = await uwf_reply(api, view="champions")
    stats = await uwf_reply(api, view="stats")
    nothing = await uwf_reply(api, season=9)

    newest, oldest = results.pages
    assert newest.startswith("**Midnight · Season 1** - Midnight Falls")
    assert newest.index("First") < newest.index("Old")
    assert "200 rank → New" in plain(newest)
    assert "→ [New](https://raider.io/guilds/eu/hellscream/New)" in newest
    [only] = older.pages
    assert only.rpartition("\n")[0] == oldest  # plus the invisible line that sets the width
    assert older.all_at_once
    assert plain(champions.pages[0]).splitlines() == [
        "1. **Old** - 🥇 1 · 🥈 1 · 🥉 0",  # the same gold, more silver
        "2. **First** - 🥇 1 · 🥈 0 · 🥉 0",
    ]
    assert plain(stats.pages[0]).startswith("1. **Old** - best place: 1, cutting edges: 2")
    assert nothing.pages == ("Nothing found.",)


async def test_an_expansion_shows_all_its_seasons_at_once(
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
                guild_name=f"{prefix} {number:02}" + "x" * 25,
                world_rank=number,
            )
            for season in (3, 1, 2)
            for number, prefix in enumerate(["Guild"] * 60, start=1)
        ],
    )
    await session.commit()
    api = ApiClient(client)

    reply = await uwf_reply(api, expansion="midnight")
    embeds = build_embeds(reply)

    assert reply.all_at_once
    assert [page.splitlines()[0] for page in reply.pages] == [
        "**Midnight · Season 1** - Boss 1",
        "**Midnight · Season 2** - Boss 2",
        "**Midnight · Season 3** - Boss 3",
    ]
    # 60 long lines per season cannot fit: every season is cut, and says how much is missing.
    assert all(page.splitlines()[-2].startswith("… and ") for page in reply.pages)
    # The same invisible last line makes all embeds equally wide, and it fits the budget.
    padding = "\u00a0" * UWF_PAD_WIDTH + "\u200b"
    assert [page.splitlines()[-1] for page in reply.pages] == [padding] * 3
    assert len(embeds) == 3
    assert sum(len(embed) for embed in embeds) <= EMBED_TOTAL_LIMIT
    assert embeds[0].title == reply.title
    # Without an expansion the answer stays paginated, newest season first.
    assert not (await uwf_reply(api)).all_at_once


async def seed_scores(session: AsyncSession) -> None:
    fortress = await add_guild(session, "Фортеця")
    other = await add_guild(session, "*Other*")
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


async def test_rank_reply_marks_the_top_at_the_end_of_the_line(
    client: AsyncClient, session: AsyncSession
) -> None:
    await seed_scores(session)

    reply = await rank_reply(ApiClient(client))

    assert "**[Aaa](https://raider.io/characters/eu/howling-fjord/Aaa)**" in reply.pages[0]
    lines = plain(reply.pages[0]).splitlines()
    assert lines[0] == "Class: all · Role: all · Guilds: all"
    assert lines[1] == "1. **Aaa** (Фортеця, Howling Fjord) - Frost Mage - RIO all: 3300.0 🏆"
    assert lines[2] == "2. **Bbb** (\\*Other\\*, Howling Fjord) - Holy Priest - RIO all: 3000.0 🎖️"
    assert lines[3] == "3. **Ccc** (no guild, Howling Fjord) - Arms Warrior - RIO all: 2500.0"
    assert len(lines) == 5  # no minimal rating: Ddd is listed as well
    assert reply.summary == "season-mn-2\n🏆 top 0.1%: EU 3200\n🎖️ top 1%: EU 2800"
    assert not reply.all_at_once


async def test_rank_reply_filters(client: AsyncClient, session: AsyncSession) -> None:
    await seed_scores(session)
    api = ApiClient(client)

    guilds = await rank_reply(api, guilds="фортеця, none")
    by_spec = await rank_reply(api, class_name="mage", spec="frost")
    by_role = await rank_reply(api, role="healer")
    nothing = await rank_reply(api, guilds="Nobody")

    assert [plain(line).split("**")[1] for line in guilds.pages[0].splitlines()[1:]] == [
        "Aaa", "Ccc", "Ddd"
    ]  # fmt: skip
    assert by_spec.pages[0].splitlines()[0].endswith("Class: Mage · Spec: frost · Guilds: all")
    assert "RIO frost: 3300.0" in by_spec.pages[0]
    assert "RIO healer: 3000.0" in by_role.pages[0]
    assert nothing.pages[0].startswith("Nothing found.")


async def test_rank_reply_explains_a_wrong_spec_without_asking_the_api() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("the API must not be asked")

    api = fake_api(httpx.MockTransport(handler))

    no_class = await rank_reply(api, spec="frost")
    wrong = await rank_reply(api, class_name="death knight", spec="holy")
    unknown = await rank_reply(api, class_name="jedi")

    assert no_class.pages == ("Choose a class to filter by a spec.",)
    assert wrong.pages == (
        "Death Knight has no spec 'holy'. Specs of Death Knight: Blood, Frost, Unholy.",
    )
    assert unknown.pages == ("Unknown class 'jedi'.",)


async def test_tournament_reply_has_a_page_per_role(
    client: AsyncClient, session: AsyncSession
) -> None:
    await seed_scores(session)

    reply = await tournament_reply(ApiClient(client), tournament_format="three_roles")
    four = await tournament_reply(ApiClient(client), tournament_format="four_roles")

    assert reply.title == "Tournament · Фортеця"
    # A page per role. Bbb plays another guild, Ccc has none.
    assert not reply.all_at_once
    assert reply.pages == (
        "**Tanks**\n1. Ddd - Guardian Druid - 1500.0",
        "**DPS**\n1. Aaa - Frost Mage - 3300.0",
    )
    assert [page.splitlines()[0] for page in four.pages] == [
        "**Tanks**",
        "**Ranged DPS**",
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
    assert all(len(page) <= MAX_DESCRIPTION for page in reply.pages)


async def test_a_tournament_without_data_says_so(
    client: AsyncClient, session: AsyncSession
) -> None:
    await add_guild(session, "Фортеця")
    await session.commit()

    reply = await tournament_reply(ApiClient(client), tournament_format="three_roles")

    assert reply.pages == ("Nothing found.",)


async def test_guild_names_link_to_raider_io() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=progress(guild_name="A B")))

    reply = await guilds_reply(fake_api(transport), limit=10, now=NOW)

    assert reply.pages[0].startswith(
        "1. **[A B](https://raider.io/guilds/eu/tarren-mill/A%20B)**, "
    )


async def test_an_expansion_too_long_with_links_is_shown_without_them(
    client: AsyncClient, session: AsyncSession
) -> None:
    await import_kills(
        session,
        [
            UwfKillCreate(
                expansion="Midnight",
                season=1,
                boss="Boss",
                realm="hellscream",
                guild_name=f"Guild {number:02}",
                world_rank=number + 1,
            )
            for number in range(50)
        ],
    )
    await session.commit()

    reply = await uwf_reply(ApiClient(client), expansion="midnight")

    [page] = reply.pages
    assert "https://" not in page
    assert "Guild 49" in page  # no result is pushed out by the links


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
    assert len(reply.pages[0]) <= MAX_DESCRIPTION
    assert reply.load_page is not None
    last = plain(await reply.load_page(2)).splitlines()
    assert len(last) == 6  # the header and the players 41-45
    assert last[1].startswith("41. ") and "Player40" in last[1]


def test_a_page_of_the_api_fits_the_line_limit_of_both_bots() -> None:
    assert RANKING_DEFAULT_LIMIT <= discord_limits.MAX_LINES
    assert RANKING_DEFAULT_LIMIT <= telegram_limits.MAX_LINES


def forever_transport() -> httpx.MockTransport:
    body = forever_progress(
        forever_entry(1, "Done", kills=[13, 9], cleared=True),
        forever_entry(2, "Almost", ruleset="normal", pulls=7, pulls_incomplete=True),
    )
    return httpx.MockTransport(lambda _: httpx.Response(200, json=body))


async def test_forever_guilds_have_the_cup_before_the_name_only_after_a_full_clear() -> None:
    reply = await guilds_reply(fake_api(forever_transport()), version="forever", limit=200, now=NOW)

    done, almost = reply.pages[0].split("\n")
    assert reply.title == f"{FOREVER_GUILDS_TITLE} · Tier 1"
    assert done.startswith("1. 🏆 ") and "PvP EU, HS 13/13, BD 9/9, 120 pulls" in done
    assert "🏆" not in almost and "PvE EU, HS 13/13, BD 8/9, 7\\* pulls" in almost
    assert reply.summary == FOREVER_INCOMPLETE_PULLS_NOTE


async def test_forever_guilds_have_no_raid_option() -> None:
    reply = await guilds_reply(
        fake_api(forever_transport()), version="forever", raid="x", limit=200
    )

    assert reply.pages == (FOREVER_NO_RAID_OPTION,)


async def test_the_asked_forever_tier_reaches_the_api() -> None:
    asked: list[str | None] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.params.get("tier"))
        if asked[-1] == "9":
            return httpx.Response(404, json={"detail": "Unknown Forever tier: 9"})
        return httpx.Response(200, json=forever_progress(forever_entry(1, "Done")))

    api = fake_api(httpx.MockTransport(answer))
    await guilds_reply(api, version="forever", tier=1, limit=200)
    unknown = await guilds_reply(api, version="forever", tier=9, limit=200)

    assert asked == ["1", "9"]
    assert unknown.pages == ("Unknown Forever tier: 9",)


async def test_retail_guilds_have_no_tier_option() -> None:
    reply = await guilds_reply(fake_api(forever_transport()), tier=1, limit=200)

    assert reply.pages == (FOREVER_ONLY_TIER_OPTION,)
