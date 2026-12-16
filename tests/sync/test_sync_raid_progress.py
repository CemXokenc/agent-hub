"""The raid progress refresh: a fake raider.io against the real test database."""

from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.wow.models import Guild, GuildRaidProgress, SyncStatus
from app.modules.wow.raids import CURRENT_RAID, RAIDS
from app.modules.wow.schemas import GuildCreate
from app.modules.wow.service import track_guilds
from app.modules.wow.sync import sync_raid_progress

Factory = async_sessionmaker[AsyncSession]
OLD_RAID = RAIDS[0].slug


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
        self.attempt_requests: list[httpx.QueryParams] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/guilds/profile"):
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
        {
            "Grim": ok(
                profile("Grim", **{OLD_RAID: ("9/9 M", 5), CURRENT_RAID.slug: ("3/9 H", 120)})
            )
        },
        {"Grim": attempts(40.5, 12.0, 30.0)},
    )

    async with fake.client() as client:
        run = await sync_raid_progress(session_factory, client)

    assert run.status == SyncStatus.SUCCESS
    rows = await stored(session_factory)
    current = rows["Grim", CURRENT_RAID.slug]
    assert (current.difficulty, current.bosses_killed, current.bosses_total) == ("heroic", 3, 9)
    assert (current.world_rank, current.pulls, current.best_percent) == (120, 3, 12.0)
    # Only the current raid has live tracking: the old one has no pulls, and costs no request.
    old = rows["Grim", OLD_RAID]
    assert (old.difficulty, old.world_rank, old.pulls, old.best_percent) == (
        "mythic",
        5,
        None,
        None,
    )
    assert [p["raid"] for p in fake.attempt_requests] == [CURRENT_RAID.slug]
    assert dict(fake.attempt_requests[0]) == {
        "raid": CURRENT_RAID.slug,
        "boss": "latest",
        "difficulty": "heroic",
        "region": "eu",
        "realm": "hellscream",
        "guild": "Grim",
        "period": "until_kill",
    }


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
        run = await sync_raid_progress(session_factory, client)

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
        run = await sync_raid_progress(session_factory, client)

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
        await sync_raid_progress(session_factory, client)

    bad = FakeRaiderIo(
        {"Alpha": httpx.Response(500), "Beta": ok(profile("Beta", **{slug: ("2/9 H", 9)}))},
    )
    async with bad.client() as client:
        run = await sync_raid_progress(session_factory, client)

    rows = await stored(session_factory)
    assert run.status == SyncStatus.PARTIAL
    assert run.details[0]["guild"] == "eu/hellscream/Alpha"
    assert rows["Alpha", slug].bosses_killed == 1  # the old data stays
    assert rows["Beta", slug].bosses_killed == 2  # a new one replaced the old
