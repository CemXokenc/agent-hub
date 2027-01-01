import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.integrations.warcraftlogs import Encounter, Pull, WarcraftLogsClient, Zone
from app.modules.wow.constants import FOREVER_FIRST_TIER_SLUG
from app.modules.wow.forever import (
    ForeverRaidNotFoundError,
    get_progress,
    list_fully_covered_guild_ids,
    save_pulls,
    save_rank,
    save_zones,
    set_raid_tier,
    set_tier_slug,
)
from app.modules.wow.forever_list import (
    ForeverEntry,
    merge_entries,
    parse_wowhub,
)
from app.modules.wow.models import ForeverBoss, ForeverRaid, Guild, GuildBossProgress
from app.modules.wow.sync import (
    import_forever_guilds,
    sync_forever,
    sync_forever_bosses,
    sync_forever_logs,
    sync_forever_ranks,
)

START = datetime(2026, 12, 10, 18, tzinfo=UTC)
ZONES = [
    Zone(id=3001, name="Onyxia", encounters=[Encounter(id=251084, name="Onyxia")]),
    Zone(id=3002, name="Hyjal Summit", encounters=[Encounter(id=3337, name="A")]),
    Zone(id=3005, name="Hyjal Summit", encounters=[Encounter(id=53337, name="A")]),
    Zone(id=3500, name="Hyjal Summit Complete Raid", encounters=[Encounter(id=30000, name="X")]),
    Zone(id=3000, name="Dungeons", encounters=[Encounter(id=10389, name="Y")]),
]


def pull(encounter: int, seconds: int, kill: bool = False) -> Pull:
    return Pull(encounter, START + timedelta(seconds=seconds), kill, 50.0)


async def add_guild(session: AsyncSession, name: str, ruleset: str = "pvp") -> int:
    guild = Guild(
        game_version="forever", region="eu", realm_slug=ruleset, name=name, is_tracked=True
    )
    session.add(guild)
    await session.commit()
    return guild.id


async def test_zones_with_one_name_are_one_raid(session: AsyncSession) -> None:
    await save_zones(session, ZONES)
    await save_zones(session, ZONES)  # safe to repeat
    raids = list(await session.scalars(select(ForeverRaid).order_by(ForeverRaid.position)))

    assert [(r.name, r.short_name) for r in raids] == [("Hyjal Summit", "HS"), ("Onyxia", "Ony")]
    assert len(list(await session.scalars(select(ForeverBoss)))) == 2


NEW_RAID = Zone(id=3600, name="Black Temple", encounters=[Encounter(id=1, name="B")])


async def test_a_new_raid_is_hidden_until_it_has_a_tier(session: AsyncSession) -> None:
    await save_zones(session, ZONES)
    await save_zones(session, [NEW_RAID, *ZONES])

    before = await get_progress(session, limit=10, offset=0)
    await set_raid_tier(session, "Black Temple", 1)
    after = await get_progress(session, limit=10, offset=0)

    assert [raid.short_name for raid in before.raids] == ["HS", "Ony"]
    assert before.tiers == [1]
    assert [raid.short_name for raid in after.raids] == ["HS", "Ony", "BT"]


async def test_each_tier_has_its_own_kills_pulls_rank_and_cup(
    session: AsyncSession, client: httpx.AsyncClient
) -> None:
    await save_zones(session, [*ZONES, NEW_RAID])
    await set_raid_tier(session, "Black Temple", 2)
    guild_id = await add_guild(session, "ATB")
    await save_pulls(session, guild_id, [pull(3337, 0, True), pull(251084, 0, True), pull(1, 0)])
    await save_rank(session, guild_id, FOREVER_FIRST_TIER_SLUG, 7)
    await session.commit()

    # Nobody has a kill in tier 2 yet, so tier 1 is still the default.
    first = (await client.get("/forever/progress")).json()
    second = (await client.get("/forever/progress", params={"tier": 2})).json()

    assert (first["tier"], first["tiers"]) == (1, [1, 2])
    item = first["items"][0]
    assert (item["kills"], item["pulls"], item["world_rank"], item["cleared"]) == (
        [1, 1],
        2,
        7,
        True,
    )
    item = second["items"][0]
    assert (item["kills"], item["pulls"], item["world_rank"], item["cleared"]) == (
        [0],
        1,
        None,
        False,
    )

    await save_pulls(session, guild_id, [pull(1, 600, True)])
    await session.commit()

    assert (await client.get("/forever/progress")).json()["tier"] == 2
    assert (await client.get("/forever/progress", params={"tier": 3})).status_code == 404
    assert (await client.get("/forever/progress", params={"tier": 0})).status_code == 422


async def test_a_second_tier_is_asked_under_its_own_slug(
    session_factory: async_sessionmaker[AsyncSession], session: AsyncSession
) -> None:
    await save_zones(session, [*ZONES, NEW_RAID])
    await set_raid_tier(session, "Black Temple", 2)
    await add_guild(session, "ATB")
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.params["raid"])
        return httpx.Response(200, json={"bosses": []})

    async with httpx.AsyncClient(
        base_url="https://x", transport=httpx.MockTransport(answer)
    ) as http:
        await sync_forever_bosses(session_factory, http)  # tier 2 has no slug yet
        await set_tier_slug(session, 2, "tier-forever-2")
        await session.commit()
        await sync_forever_bosses(session_factory, http)

    assert asked == ["tier-forever-1", "tier-forever-1", "tier-forever-2"]


async def test_an_unknown_raid_cannot_get_a_tier(session: AsyncSession) -> None:
    with pytest.raises(ForeverRaidNotFoundError):
        await set_raid_tier(session, "Nowhere", 1)


async def test_pulls_are_counted_once_and_up_to_the_first_kill(session: AsyncSession) -> None:
    await save_zones(session, ZONES)
    guild_id = await add_guild(session, "ATB")
    logged = [
        pull(3337, 0),
        pull(53337, 5),  # the same pull by another logger, under the other id
        pull(3337, 600, kill=True),
        pull(3337, 9000),  # farm after the kill
        pull(251084, 0),
        pull(999, 0),  # not a raid boss
    ]

    assert await save_pulls(session, guild_id, logged) == 4
    assert await save_pulls(session, guild_id, logged) == 0
    row = (await get_progress(session, limit=10, offset=0)).rows[0]

    assert (row.kills, row.pulls, row.pulls_incomplete) == ([1, 0], 3, False)


async def test_raider_io_wins_and_missing_pulls_are_marked(session: AsyncSession) -> None:
    await save_zones(session, ZONES)
    guild_id = await add_guild(session, "ATB")
    await save_pulls(session, guild_id, [pull(3337, 0, kill=True)])
    bosses = {boss.name: boss.id for boss in await session.scalars(select(ForeverBoss))}
    session.add(GuildBossProgress(guild_id=guild_id, boss_id=bosses["A"], pulls=7))
    session.add(GuildBossProgress(guild_id=guild_id, boss_id=bosses["Onyxia"], killed_at=START))
    await session.commit()

    row = (await get_progress(session, limit=10, offset=0)).rows[0]

    assert (row.kills, row.pulls, row.pulls_incomplete) == ([1, 1], 7, True)


async def test_order_is_kills_then_time_and_keeps_guilds_without_kills(
    session: AsyncSession, client: httpx.AsyncClient
) -> None:
    await save_zones(session, ZONES)
    for name, rank, kills in (
        ("Low", None, 1),
        ("Second", 50, 1),
        ("First", 900, 2),
        ("Zero", 1, 0),
    ):
        guild_id = await add_guild(session, name)
        await save_pulls(session, guild_id, [pull(3337, 0, kills > 0), pull(251084, 0, kills > 1)])
        await save_rank(session, guild_id, FOREVER_FIRST_TIER_SLUG, rank)
    await session.commit()

    body = (await client.get("/forever/progress")).json()

    assert [item["guild"] for item in body["items"]] == ["First", "Low", "Second", "Zero"]
    assert body["total"] == 4
    assert body["items"][0]["kills"] == [1, 1]
    # Every boss of both raids: the cup. "Low" missed Onyxia.
    assert [item["cleared"] for item in body["items"]][:2] == [True, False]


def test_the_wowhub_page_is_read_and_merged() -> None:
    page = (
        '<a href="https://forever.raiderio.com/guilds/us/normal/mova">x</a>'
        '<a href="https://forever.raider.io/guilds/eu/pvp/Third%20Divisi%C3%B8n">y</a>'
        '<a href="https://forever.raider.io/guilds/us/normal/MOVA">z</a>'
    )

    merged = merge_entries(parse_wowhub(page))

    assert [(e.region, e.ruleset, e.name) for e in merged] == [
        ("us", "normal", "mova"),
        ("eu", "pvp", "Third Divisiøn"),
    ]


def raider_io(request: httpx.Request) -> httpx.Response:
    params = request.url.params
    if params["name"] == "Ghost" or (params["region"] == "eu" and params["name"] == "motahka"):
        return httpx.Response(400, json={"message": "Could not find requested guild"})
    rank = {"world": 12, "region": 5, "realm": 1}
    return httpx.Response(
        200,
        json={
            "name": params["name"].upper(),
            "raid_progression": {},
            "raid_rankings": {FOREVER_FIRST_TIER_SLUG: {"normal": rank}},
            "raid_encounters": [],
        },
    )


async def test_import_finds_the_region_and_ranks_are_stored(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    entries = [ForeverEntry("pvp", "motahka"), ForeverEntry("pvp", "Ghost")]
    async with httpx.AsyncClient(
        base_url="https://x", transport=httpx.MockTransport(raider_io)
    ) as http:
        result = await import_forever_guilds(session_factory, http, entries)
        run = await sync_forever_ranks(session_factory, http)

    assert result.stored == ["us/pvp/motahka"]
    assert result.not_found == ["pvp/Ghost"]
    assert (run.items_ok, run.items_failed) == (1, 0)


def profile_with_kills(*names: str) -> httpx.MockTransport:
    def answer(request: httpx.Request) -> httpx.Response:
        if "live-tracking" in request.url.path:
            return httpx.Response(200, json={"bosses": []})
        kills = [{"name": name, "defeatedAt": "2026-12-27T23:22:52.000Z"} for name in names]
        body = {
            "name": "ATB",
            "raid_progression": {},
            "raid_rankings": {},
            "raid_encounters": kills,
        }
        return httpx.Response(200, json=body)

    return httpx.MockTransport(answer)


async def test_a_kill_only_in_the_guild_profile_puts_the_guild_in_the_table(
    session_factory: async_sessionmaker[AsyncSession], session: AsyncSession
) -> None:
    await add_guild(session, "ATB")
    transport = profile_with_kills("A", "?")  # "?" is not a boss of our raids
    async with httpx.AsyncClient(base_url="https://x", transport=transport) as http:
        # Without stored raids there is nothing to match a kill to.
        await sync_forever(session_factory, http, None)
        row = (await get_progress(session, limit=10, offset=0)).rows[0]
        assert row.kills == []
        await save_zones(session, ZONES)
        await session.commit()
        await sync_forever(session_factory, http, None)

    row = (await get_progress(session, limit=10, offset=0)).rows[0]
    assert (row.kills, row.pulls, row.pulls_incomplete) == ([1, 0], 0, True)
    assert await stored_bosses(session_factory) == {"A": (True, None, None)}


async def test_the_first_run_already_stores_the_kills(
    session_factory: async_sessionmaker[AsyncSession], session: AsyncSession
) -> None:
    await add_guild(session, "Ghost")  # not on Warcraft Logs
    async with (
        httpx.AsyncClient(base_url="https://x", transport=profile_with_kills("A")) as http,
        httpx.AsyncClient(base_url="https://x", transport=warcraft_logs(1.0)) as wcl_http,
    ):
        await sync_forever(session_factory, http, WarcraftLogsClient(wcl_http, "id", "secret"))

    assert await stored_bosses(session_factory) == {"A": (True, None, None)}


async def test_a_kill_of_the_profile_keeps_the_pulls(
    session_factory: async_sessionmaker[AsyncSession], session: AsyncSession
) -> None:
    await save_zones(session, ZONES)
    await add_guild(session, "ATB")
    await run_bosses(session_factory, live_boss(3337, "A", 6, False))

    async with httpx.AsyncClient(base_url="https://x", transport=profile_with_kills("A")) as http:
        await sync_forever_ranks(session_factory, http)

    assert await stored_bosses(session_factory) == {"A": (True, 6, 40.5)}


def warcraft_logs(spent: float) -> httpx.MockTransport:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth/token":
            return httpx.Response(200, json={"access_token": "t"})
        body = json.loads(request.content)
        query = body["query"]
        if "worldData" in query:
            zones = [zone.model_dump() for zone in ZONES]
            return httpx.Response(
                200, json={"data": {"worldData": {"expansions": [{"zones": zones}]}}}
            )
        if "guildData" in query:
            found = None if body["variables"]["name"] == "Ghost" else {"id": 7}
            return httpx.Response(200, json={"data": {"guildData": {"guild": found}}})
        fight = {"encounterID": 3337, "kill": True, "startTime": 1000, "bossPercentage": 0.0}
        reports = {"has_more_pages": False, "data": [{"startTime": 0, "fights": [fight]}]}
        points = {"limitPerHour": 1000, "pointsSpentThisHour": spent}
        data = {"rateLimitData": points, "reportData": {"reports": reports}}
        return httpx.Response(200, json={"data": data})

    return httpx.MockTransport(answer)


@pytest.mark.parametrize(("spent", "read"), [(1.0, 2), (999.0, 1)])
async def test_logs_are_read_until_the_points_run_low(
    session_factory: async_sessionmaker[AsyncSession],
    session: AsyncSession,
    spent: float,
    read: int,
) -> None:
    for name in ("One", "Two", "Ghost"):
        await add_guild(session, name, "rp")
    async with httpx.AsyncClient(base_url="https://x", transport=warcraft_logs(spent)) as http:
        run = await sync_forever_logs(session_factory, WarcraftLogsClient(http, "id", "secret"))

    async with session_factory() as fresh:
        done = list(await fresh.scalars(select(Guild).where(Guild.wcl_guild_id.is_not(None))))
    assert run.items_failed == 0
    assert len(done) == read
    assert all(guild.wcl_synced_until for guild in done)


# The shape of a real answer for ATB (2026-12-31), cut to what matters.
def live_boss(encounter: int, name: str, pulls: int, defeated: bool) -> dict[str, object]:
    return {
        "boss": {"wowEncounterId": encounter, "name": name},
        "bestPercent": 0 if defeated else 100 if not pulls else 40.5,
        "pullCount": pulls,
        "pullEndedAt": "2026-12-16T18:19:58.819Z" if pulls else None,
        "isDefeated": 1 if defeated else False,
    }


def live_tracking(
    *bosses: dict[str, object], pulls: list[dict[str, Any]] | None = None
) -> httpx.MockTransport:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("raid-pulls"):
            return httpx.Response(200, json={"pulls": pulls or []})
        return httpx.Response(200, json={"bosses": list(bosses)})

    return httpx.MockTransport(answer)


async def test_the_kill_time_is_the_first_successful_pull(
    session_factory: async_sessionmaker[AsyncSession], session: AsyncSession
) -> None:
    await save_zones(session, ZONES)
    await add_guild(session, "ATB")
    details = [
        {"is_success": False, "pull_ended_at": "2026-12-12T22:03:37Z"},
        {"is_success": True, "pull_ended_at": "2026-12-20T20:00:00Z"},
        {"is_success": True, "pull_ended_at": "2026-12-17T20:09:45Z"},
    ]
    pulls = [{"encounter": {"wowEncounterId": 3337}, "details": details}]
    transport = live_tracking(live_boss(3337, "A", 3, True), pulls=pulls)

    async with httpx.AsyncClient(base_url="https://x", transport=transport) as http:
        await sync_forever_bosses(session_factory, http)

    async with session_factory() as fresh:
        killed_at = await fresh.scalar(select(GuildBossProgress.killed_at))
    assert killed_at == datetime(2026, 12, 17, 20, 9, 45, tzinfo=UTC)


async def run_bosses(
    session_factory: async_sessionmaker[AsyncSession], *bosses: dict[str, object]
) -> None:
    transport = live_tracking(*bosses)
    async with httpx.AsyncClient(base_url="https://x", transport=transport) as http:
        run = await sync_forever_bosses(session_factory, http)
    assert run.items_failed == 0


async def stored_bosses(
    session_factory: async_sessionmaker[AsyncSession],
) -> dict[str, tuple[bool, int | None, float | None]]:
    statement = select(ForeverBoss.name, GuildBossProgress).join(
        GuildBossProgress, GuildBossProgress.boss_id == ForeverBoss.id
    )
    async with session_factory() as fresh:
        return {
            name: (row.killed_at is not None, row.pulls, row.best_percent)
            for name, row in await fresh.execute(statement)
        }


async def test_bosses_are_matched_by_id_or_name(
    session_factory: async_sessionmaker[AsyncSession], session: AsyncSession
) -> None:
    await save_zones(session, ZONES)
    await add_guild(session, "ATB")

    await run_bosses(
        session_factory,
        live_boss(1084, "Onyxia", 1, True),  # the logs know it as 251084
        live_boss(3337, "Other spelling", 4, False),
        live_boss(9999, "Unknown", 2, True),
    )

    assert await stored_bosses(session_factory) == {
        "Onyxia": (True, 1, 0.0),
        "A": (False, 4, 40.5),
    }


async def test_a_boss_without_data_is_not_stored(
    session_factory: async_sessionmaker[AsyncSession], session: AsyncSession
) -> None:
    await save_zones(session, ZONES)
    await add_guild(session, "ATB")

    await run_bosses(session_factory, live_boss(3337, "A", 0, False))

    assert await stored_bosses(session_factory) == {}


async def test_a_poorer_answer_keeps_the_kill_and_the_pulls(
    session_factory: async_sessionmaker[AsyncSession], session: AsyncSession
) -> None:
    await save_zones(session, ZONES)
    await add_guild(session, "ATB")

    await run_bosses(session_factory, live_boss(3337, "A", 6, True))
    await run_bosses(session_factory, live_boss(3337, "A", 0, True))
    await run_bosses(session_factory, live_boss(3337, "A", 2, False))

    assert await stored_bosses(session_factory) == {"A": (True, 2, 0.0)}


@pytest.mark.parametrize(("onyxia_pulls", "covered"), [(3, True), (0, False)])
async def test_logs_are_skipped_only_with_every_kill_and_pull_count(
    session_factory: async_sessionmaker[AsyncSession],
    session: AsyncSession,
    onyxia_pulls: int,
    covered: bool,
) -> None:
    await save_zones(session, ZONES)
    guild_id = await add_guild(session, "ATB")
    await run_bosses(
        session_factory,
        live_boss(3337, "A", 6, True),
        live_boss(1084, "Onyxia", onyxia_pulls, True),
    )

    assert (guild_id in await list_fully_covered_guild_ids(session)) is covered
    async with httpx.AsyncClient(base_url="https://x", transport=warcraft_logs(1.0)) as http:
        await sync_forever_logs(session_factory, WarcraftLogsClient(http, "id", "secret"))
    async with session_factory() as fresh:
        guild = await fresh.get_one(Guild, guild_id)
    assert (guild.wcl_guild_id is None) is covered


async def test_no_logs_when_the_raids_cannot_be_read(
    session_factory: async_sessionmaker[AsyncSession], session: AsyncSession
) -> None:
    await add_guild(session, "ATB")
    down = httpx.MockTransport(lambda _: httpx.Response(500))
    async with (
        httpx.AsyncClient(base_url="https://x", transport=live_tracking()) as http,
        httpx.AsyncClient(base_url="https://x", transport=down) as wcl_http,
    ):
        runs = await sync_forever(session_factory, http, WarcraftLogsClient(wcl_http, "id", "s"))

    assert [run.kind for run in runs] == ["forever_ranks", "forever_bosses"]
