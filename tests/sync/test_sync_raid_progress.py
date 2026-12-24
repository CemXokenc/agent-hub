"""The raid progress refresh: a fake raider.io against the real test database."""

from datetime import datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.wow.models import Guild, GuildRaidProgress, SyncStatus
from app.modules.wow.raids import CURRENT_RAID, PREVIOUS_ENDS, RAIDS, Raid
from app.modules.wow.regions import Region
from app.modules.wow.schemas import GuildCreate
from app.modules.wow.service import track_guilds
from app.modules.wow.sync import (
    RecheckAction,
    backfill_raid_history,
    recheck_raid_history,
    sync_raid_progress,
)

Factory = async_sessionmaker[AsyncSession]
OLD_RAID = RAIDS[0].slug
# Inside the season of the current raid, after all the others have ended.
NOW = CURRENT_RAID.ends[Region.EU] - timedelta(days=1)


def profile(name: str, **raids: tuple[str, int | None]) -> dict[str, Any]:
    """A guild profile: raid slug -> (summary, world rank of its difficulty)."""
    ranks: dict[str, dict[str, Any]] = {}
    for slug, (summary, rank) in raids.items():
        difficulty = {"N": "normal", "H": "heroic", "M": "mythic"}[summary[-1]]
        ranks[slug] = {difficulty: {"world": rank}}
    return {
        "name": name,
        "raid_progression": {slug: {"summary": summary} for slug, (summary, _) in raids.items()},
        "raid_rankings": ranks,
    }


class FakeRaiderIo:
    def __init__(
        self,
        profiles: dict[str, httpx.Response],
        attempts: dict[str, httpx.Response] | None = None,
    ) -> None:
        self.profiles = profiles
        self.attempts = attempts or {}
        self.profile_requests: list[httpx.QueryParams] = []
        self.attempt_requests: list[httpx.QueryParams] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/guilds/profile"):
            self.profile_requests.append(request.url.params)
            return self.profiles[request.url.params["name"]]
        assert request.url.path.endswith("/live-tracking/guild/boss-attempts")
        self.attempt_requests.append(request.url.params)
        return self.attempts.get(request.url.params["guild"], httpx.Response(200, json={}))

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url="https://raider.io/api/v1", transport=httpx.MockTransport(self)
        )


def ok(body: dict[str, Any]) -> httpx.Response:
    return httpx.Response(200, json=body)


def attempts(*percents: float | None) -> httpx.Response:
    return ok({"attempts": [{"overallPercent": p} for p in percents]})


async def track(factory: Factory, *names: str) -> None:
    async with factory.begin() as session:
        await track_guilds(
            session, [GuildCreate(region="eu", realm_slug="hellscream", name=n) for n in names]
        )


async def stored(factory: Factory) -> dict[tuple[str, str], GuildRaidProgress]:
    async with factory() as session:
        rows = await session.execute(
            select(Guild.name, GuildRaidProgress).join(
                GuildRaidProgress, GuildRaidProgress.guild_id == Guild.id
            )
        )
        return {(name, row.raid_slug): row for name, row in rows}


async def test_progress_pulls_and_best_percent_are_stored(session_factory: Factory) -> None:
    await track(session_factory, "Grim")
    fake = FakeRaiderIo(
        {"Grim": ok(profile("Grim", **{CURRENT_RAID.slug: ("3/9 H", 120)}))},
        {"Grim": attempts(40.5, 12.0, 30.0)},
    )

    async with fake.client() as client:
        run = await sync_raid_progress(session_factory, client, now=NOW)

    assert run.status == SyncStatus.SUCCESS
    current = (await stored(session_factory))["Grim", CURRENT_RAID.slug]
    assert (current.difficulty, current.bosses_killed, current.bosses_total) == ("heroic", 3, 9)
    assert (current.world_rank, current.pulls, current.best_percent) == (120, 3, 12.0)
    # The worker asks only about the current raid: finished ones are never rewritten.
    assert [p["fields"] for p in fake.profile_requests] == [
        f"raid_rankings:{CURRENT_RAID.slug},raid_progression:{CURRENT_RAID.slug}"
    ]
    assert dict(fake.attempt_requests[0]) == {
        "raid": CURRENT_RAID.slug,
        "boss": "latest",
        "difficulty": "heroic",
        "region": "eu",
        "realm": "hellscream",
        "guild": "Grim",
        "period": "until_kill",
    }


async def test_nothing_is_asked_after_the_end_of_the_season(session_factory: Factory) -> None:
    await track(session_factory, "Grim")
    fake = FakeRaiderIo({})

    async with fake.client() as client:
        run = await sync_raid_progress(session_factory, client, now=CURRENT_RAID.ends[Region.EU])

    assert run.status == SyncStatus.SUCCESS
    assert fake.profile_requests == []
    assert await stored(session_factory) == {}


async def test_the_guards_for_pulls_and_ranks(session_factory: Factory) -> None:
    await track(session_factory, "Killed", "Done", "Unranked", "Broken")
    slug = CURRENT_RAID.slug
    fake = FakeRaiderIo(
        {
            "Killed": ok(profile("Killed", **{slug: ("4/9 M", 7)})),
            "Done": ok(profile("Done", **{slug: ("9/9 M", 1)})),
            "Unranked": ok(profile("Unranked", **{slug: ("2/9 N", 0)})),
            "Broken": ok(profile("Broken", **{slug: ("1/9 N", 3000)})),
        },
        {
            "Killed": attempts(30.0, 0.0),  # the boss died on the last pull
            "Done": attempts(20.0, 5.0),  # all bosses are dead
            "Unranked": attempts(50.0),
            "Broken": httpx.Response(500),  # live tracking is down: the guild is still saved
        },
    )

    async with fake.client() as client:
        run = await sync_raid_progress(session_factory, client, now=NOW)

    rows = await stored(session_factory)
    assert run.status == SyncStatus.SUCCESS
    assert (rows["Killed", slug].pulls, rows["Killed", slug].best_percent) == (2, None)
    assert (rows["Done", slug].pulls, rows["Done", slug].best_percent) == (2, None)
    assert (rows["Unranked", slug].world_rank, rows["Unranked", slug].best_percent) == (None, 50.0)
    assert (rows["Broken", slug].pulls, rows["Broken", slug].best_percent) == (None, None)
    assert rows["Broken", slug].world_rank == 3000


async def test_a_guild_without_progress_gets_no_rows(session_factory: Factory) -> None:
    await track(session_factory, "Idle", "Fresh")
    fake = FakeRaiderIo(
        {
            "Idle": ok({"name": "Idle", "raid_progression": {}, "raid_rankings": {}}),
            "Fresh": ok(profile("Fresh", **{CURRENT_RAID.slug: ("0/0 N", None)})),
        }
    )

    async with fake.client() as client:
        run = await sync_raid_progress(session_factory, client, now=NOW)

    assert run.status == SyncStatus.SUCCESS
    assert await stored(session_factory) == {}
    assert fake.attempt_requests == []


async def test_a_failed_guild_keeps_its_data_and_does_not_stop_the_others(
    session_factory: Factory,
) -> None:
    await track(session_factory, "Alpha", "Beta")
    slug = CURRENT_RAID.slug
    good = FakeRaiderIo(
        {n: ok(profile(n, **{slug: ("1/9 H", 10)})) for n in ("Alpha", "Beta")},
    )
    async with good.client() as client:
        await sync_raid_progress(session_factory, client, now=NOW)

    bad = FakeRaiderIo(
        {"Alpha": httpx.Response(500), "Beta": ok(profile("Beta", **{slug: ("2/9 H", 9)}))},
    )
    async with bad.client() as client:
        run = await sync_raid_progress(session_factory, client, now=NOW)

    rows = await stored(session_factory)
    assert run.status == SyncStatus.PARTIAL
    assert run.details[0]["guild"] == "eu/hellscream/Alpha"
    assert rows["Alpha", slug].bosses_killed == 1  # the old data stays
    assert rows["Beta", slug].bosses_killed == 2  # a new one replaced the old


class FakeHistory:
    """Profiles and kill dates of one guild: {(raid, difficulty): dates}."""

    def __init__(self, kills: dict[tuple[str, str], list[datetime]], rank: int = 1244) -> None:
        self.kills = kills
        self.rank = rank
        self.requests: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        fields = request.url.params["fields"]
        self.requests.append(fields)
        if fields.startswith("raid_encounters:"):
            _, raid, difficulty = fields.split(":")
            dates = self.kills.get((raid, difficulty), [])
            return ok({"raid_encounters": [{"defeatedAt": at.isoformat()} for at in dates]})
        progression: dict[str, dict[str, Any]] = {}
        rankings: dict[str, dict[str, Any]] = {}
        for (raid, difficulty), dates in self.kills.items():
            entry = progression.setdefault(raid, {"total_bosses": 9})
            entry[f"{difficulty}_bosses_killed"] = len(dates)
            rankings.setdefault(raid, {})[difficulty] = {"world": self.rank}
        return ok({"name": "Grim", "raid_progression": progression, "raid_rankings": rankings})

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url="https://raider.io/api/v1", transport=httpx.MockTransport(self)
        )


async def test_backfill_counts_only_the_kills_of_the_season(session_factory: Factory) -> None:
    await track(session_factory, "Grim")
    clean, late, only_heroic = RAIDS[0], RAIDS[1], RAIDS[2]
    day = timedelta(days=1)

    def before(raid: Raid) -> datetime:
        return raid.ends[Region.EU] - day

    def after(raid: Raid) -> datetime:
        return raid.ends[Region.EU] + day

    fake = FakeHistory(
        {
            (clean.slug, "mythic"): [before(clean)] * 3,
            (late.slug, "mythic"): [before(late), after(late)],
            (only_heroic.slug, "mythic"): [after(only_heroic)],
            (only_heroic.slug, "heroic"): [before(only_heroic)] * 9,
        }
    )

    async with fake.client() as client:
        run = await backfill_raid_history(session_factory, client, now=NOW)

    rows = await stored(session_factory)
    results = {
        slug: (row.difficulty, row.bosses_killed, row.world_rank) for (_, slug), row in rows.items()
    }
    assert run.status == SyncStatus.SUCCESS
    assert results == {
        clean.slug: ("mythic", 3, 1244),
        late.slug: ("mythic", 1, 1244),  # the rank of raider.io, despite the late kill
        only_heroic.slug: ("heroic", 9, 1244),
    }


async def test_backfill_never_touches_an_existing_row(session_factory: Factory) -> None:
    await track(session_factory, "Grim")
    raid = RAIDS[0]
    kills = {(raid.slug, "mythic"): [raid.ends[Region.EU] - timedelta(days=1)]}
    async with FakeHistory(kills, rank=1619).client() as client:
        await backfill_raid_history(session_factory, client, now=NOW)

    again = FakeHistory(kills, rank=5)
    async with again.client() as client:
        await backfill_raid_history(session_factory, client, now=NOW)

    assert (await stored(session_factory))["Grim", raid.slug].world_rank == 1619
    # Only the other finished raids are asked about, and never the current one.
    assert len(again.requests) == 1
    assert raid.slug not in again.requests[0]
    assert CURRENT_RAID.slug not in again.requests[0]


MANAFORGE = next(raid for raid in RAIDS if raid.slug == "manaforge-omega")
# A kill made between the real end of the season and the wrong one that was used before.
LATE = PREVIOUS_ENDS[MANAFORGE.slug][Region.EU] - timedelta(days=1)
IN_SEASON = MANAFORGE.ends[Region.EU] - timedelta(days=1)


async def put_row(
    factory: Factory,
    raid_slug: str,
    killed: int,
    rank: int | None,
    difficulty: str = "mythic",
) -> None:
    async with factory.begin() as session:
        guild_id = await session.scalar(select(Guild.id).where(Guild.name == "Grim"))
        session.add(
            GuildRaidProgress(
                guild_id=guild_id,
                raid_slug=raid_slug,
                difficulty=difficulty,
                bosses_killed=killed,
                bosses_total=9,
                world_rank=rank,
            )
        )


async def recheck(
    factory: Factory, fake: FakeHistory, *, apply: bool = True
) -> list[tuple[RecheckAction, str]]:
    async with fake.client() as client:
        run, changes = await recheck_raid_history(factory, client, apply=apply, now=NOW)
    assert run.status == SyncStatus.SUCCESS
    return [(change.action, change.raid_slug) for change in changes]


async def results(factory: Factory) -> dict[str, tuple[str, int, int | None]]:
    rows = await stored(factory)
    return {
        slug: (row.difficulty, row.bosses_killed, row.world_rank) for (_, slug), row in rows.items()
    }


async def test_recheck_removes_late_kills_and_is_a_no_op_the_second_time(
    session_factory: Factory,
) -> None:
    await track(session_factory, "Grim")
    await put_row(session_factory, MANAFORGE.slug, 3, 1244)  # as the wrong end date gave it
    fake = FakeHistory({(MANAFORGE.slug, "mythic"): [IN_SEASON, IN_SEASON, LATE]})

    assert await recheck(session_factory, fake) == [(RecheckAction.UPDATE, MANAFORGE.slug)]
    assert await results(session_factory) == {MANAFORGE.slug: ("mythic", 2, 1244)}
    assert await recheck(session_factory, fake) == []


async def test_recheck_falls_back_to_an_easier_difficulty(session_factory: Factory) -> None:
    await track(session_factory, "Grim")
    await put_row(session_factory, MANAFORGE.slug, 1, 1244)
    fake = FakeHistory(
        {(MANAFORGE.slug, "mythic"): [LATE], (MANAFORGE.slug, "heroic"): [IN_SEASON] * 9}
    )

    await recheck(session_factory, fake)

    assert await results(session_factory) == {MANAFORGE.slug: ("heroic", 9, 1244)}


async def test_recheck_deletes_a_row_without_kills_in_the_season(session_factory: Factory) -> None:
    await track(session_factory, "Grim")
    await put_row(session_factory, MANAFORGE.slug, 1, 1244)
    fake = FakeHistory({(MANAFORGE.slug, "mythic"): [LATE]})

    assert await recheck(session_factory, fake) == [(RecheckAction.DELETE, MANAFORGE.slug)]
    assert await results(session_factory) == {}


async def test_recheck_fills_the_rank_left_empty_because_of_late_kills(
    session_factory: Factory,
) -> None:
    await track(session_factory, "Grim")
    raid = RAIDS[0]
    await put_row(session_factory, raid.slug, 1, None)
    day = timedelta(days=1)
    fake = FakeHistory({(raid.slug, "mythic"): [raid.ends[Region.EU] - day, NOW]})

    assert await recheck(session_factory, fake) == [(RecheckAction.UPDATE, raid.slug)]
    assert await results(session_factory) == {raid.slug: ("mythic", 1, 1244)}


async def test_recheck_keeps_a_manual_correction(session_factory: Factory) -> None:
    await track(session_factory, "Grim")
    await put_row(session_factory, MANAFORGE.slug, 3, 999)  # the rank was fixed by hand
    fake = FakeHistory({(MANAFORGE.slug, "mythic"): [IN_SEASON, IN_SEASON, LATE]})

    assert await recheck(session_factory, fake) == [(RecheckAction.KEEP, MANAFORGE.slug)]
    assert await results(session_factory) == {MANAFORGE.slug: ("mythic", 3, 999)}


async def test_recheck_dry_run_changes_nothing(session_factory: Factory) -> None:
    await track(session_factory, "Grim")
    await put_row(session_factory, MANAFORGE.slug, 1, 1244)
    fake = FakeHistory({(MANAFORGE.slug, "mythic"): [LATE]})

    changes = await recheck(session_factory, fake, apply=False)

    assert changes == [(RecheckAction.DELETE, MANAFORGE.slug)]
    assert await results(session_factory) == {MANAFORGE.slug: ("mythic", 1, 1244)}


async def test_recheck_keeps_the_rows_when_raider_io_fails(session_factory: Factory) -> None:
    await track(session_factory, "Grim")
    await put_row(session_factory, MANAFORGE.slug, 1, 1244)
    transport = httpx.MockTransport(lambda request: httpx.Response(400, json={}))

    async with httpx.AsyncClient(
        base_url="https://raider.io/api/v1", transport=transport
    ) as client:
        run, changes = await recheck_raid_history(session_factory, client, apply=True, now=NOW)

    assert run.items_failed == 1
    assert changes == []
    assert await results(session_factory) == {MANAFORGE.slug: ("mythic", 1, 1244)}
