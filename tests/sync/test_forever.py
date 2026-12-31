import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.integrations.warcraftlogs import Encounter, Pull, WarcraftLogsClient, Zone
from app.modules.wow.constants import FOREVER_RAIDERIO_RAID
from app.modules.wow.forever import get_progress, save_pulls, save_rank, save_zones
from app.modules.wow.forever_list import (
    ForeverEntry,
    merge_entries,
    parse_owner_list,
    parse_wowhub,
)
from app.modules.wow.models import ForeverBoss, ForeverRaid, Guild, GuildBossProgress
from app.modules.wow.sync import import_forever_guilds, sync_forever_logs, sync_forever_ranks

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


async def test_a_new_raid_becomes_the_last_column(session: AsyncSession) -> None:
    await save_zones(session, ZONES)
    new = Zone(id=3600, name="Black Temple", encounters=[Encounter(id=1, name="B")])
    await save_zones(session, [new, *ZONES])

    progress = await get_progress(session, limit=10, offset=0)

    assert [raid.short_name for raid in progress.raids] == ["HS", "Ony", "BT"]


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


async def test_order_is_kills_then_rank(session: AsyncSession, client: httpx.AsyncClient) -> None:
    await save_zones(session, ZONES)
    for name, rank, kills in (("Low", None, 1), ("Second", 50, 1), ("First", 900, 2), ("No", 1, 0)):
        guild_id = await add_guild(session, name)
        await save_pulls(session, guild_id, [pull(3337, 0, kills > 0), pull(251084, 0, kills > 1)])
        await save_rank(session, guild_id, rank)
    await session.commit()

    body = (await client.get("/forever/progress")).json()

    assert [item["guild"] for item in body["items"]] == ["First", "Second", "Low"]
    assert body["total"] == 3
    assert body["items"][0]["kills"] == [1, 1]


def test_lists_are_read_and_merged() -> None:
    owner = parse_owner_list("PvP - Will or Death (WOD)\n\nPvE - MOVA\nRP-PvP - Fair\n")
    page = (
        '<a href="https://forever.raiderio.com/guilds/us/normal/mova">x</a>'
        '<a href="https://forever.raider.io/guilds/eu/pvp/Third%20Divisi%C3%B8n">y</a>'
    )

    merged = merge_entries(parse_wowhub(page), owner)

    assert [(e.region, e.ruleset, e.name) for e in merged] == [
        ("us", "normal", "mova"),
        ("eu", "pvp", "Third Divisiøn"),
        (None, "pvp", "Will or Death"),
        (None, "pvp-rp", "Fair"),
    ]
    with pytest.raises(ValueError, match="Not a guild line"):
        parse_owner_list("ATB")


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
            "raid_rankings": {FOREVER_RAIDERIO_RAID: {"normal": rank}},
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
